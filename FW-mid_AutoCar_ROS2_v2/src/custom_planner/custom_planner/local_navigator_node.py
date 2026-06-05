#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Simple closed-loop path follower for the custom A* planner.

Input:
  /goal_pose from RViz
  TF: map -> base_link, or global_frame -> robot_frame

Output:
  /cmd_vel geometry_msgs/Twist

This is intentionally simple for the first real-car closed-loop test. Later it can
be replaced by DWA/DWB/Nav2 while keeping the same /cmd_vel -> UDP bridge.
"""

import math
from typing import List, Optional, Tuple

import rclpy
from rclpy.node import Node
from rclpy.time import Time

from geometry_msgs.msg import PoseStamped, Twist
from nav_msgs.msg import Path, OccupancyGrid
from nav_msgs.srv import GetPlan

from custom_planner.dynamic_obstacle_layer import DynamicObstacleLayer
from custom_planner.pid_controller import PIDPathController
from custom_planner.local_avoidance_planner import LocalAvoidancePlanner

import tf2_ros


Point2D = Tuple[float, float]
Pose2D = Tuple[float, float, float]


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def normalize_angle(angle: float) -> float:
    while angle > math.pi:
        angle -= 2.0 * math.pi
    while angle < -math.pi:
        angle += 2.0 * math.pi
    return angle


def yaw_from_quaternion(q) -> float:
    siny_cosp = 2.0 * (q.w * q.z + q.x * q.y)
    cosy_cosp = 1.0 - 2.0 * (q.y * q.y + q.z * q.z)
    return math.atan2(siny_cosp, cosy_cosp)


class LocalNavigator(Node):
    def __init__(self) -> None:
        super().__init__('local_navigator_node')

        self.declare_parameter('global_frame', 'map')
        self.declare_parameter('robot_frame', 'base_link')
        self.declare_parameter('cmd_vel_topic', '/cmd_vel')
        self.declare_parameter('plan_topic', '/local_navigator/global_plan')
        self.declare_parameter('planner_service', '/astar_planner_node/get_plan')

        self.declare_parameter('controller_type', 'pid')  # pid / dwa
        self.declare_parameter('control_rate', 10.0)
        self.declare_parameter('lookahead_distance', 0.5)
        self.declare_parameter('waypoint_tolerance', 0.15)
        self.declare_parameter('goal_tolerance', 0.20)
        self.declare_parameter('max_vx', 0.25)
        self.declare_parameter('max_vy', 0.25)
        self.declare_parameter('max_wz', 0.6)      # rad/s
        self.declare_parameter('k_xy', 0.8)
        self.declare_parameter('k_yaw', 1.2)
        self.declare_parameter('face_path', True)

        self.declare_parameter('dynamic_avoidance_mode', 'local_replan')  # off / stop / local_replan

        # DWA parameters
        self.declare_parameter('costmap_topic', '/astar_planner_node/costmap')
        self.declare_parameter('dwa_sim_time', 1.2)
        self.declare_parameter('dwa_dt', 0.1)
        self.declare_parameter('vx_samples', 7)
        self.declare_parameter('vy_samples', 7)
        self.declare_parameter('wz_samples', 9)

        self.declare_parameter('max_acc_v', 0.35)      # m/s^2
        self.declare_parameter('max_acc_wz', 0.8)      # rad/s^2
        self.declare_parameter('allow_reverse', False)

        self.declare_parameter('path_weight', 2.5)
        self.declare_parameter('goal_weight', 1.0)
        self.declare_parameter('heading_weight', 0.6)
        self.declare_parameter('obstacle_weight', 3.0)
        self.declare_parameter('smooth_weight', 0.4)
        self.declare_parameter('speed_weight', 0.15)



        self.global_frame = str(self.get_parameter('global_frame').value)
        self.robot_frame = str(self.get_parameter('robot_frame').value)
        self.controller_type = str(self.get_parameter('controller_type').value).lower()
        self.lookahead_distance = float(self.get_parameter('lookahead_distance').value)
        self.waypoint_tolerance = float(self.get_parameter('waypoint_tolerance').value)
        self.goal_tolerance = float(self.get_parameter('goal_tolerance').value)
        self.max_vx = float(self.get_parameter('max_vx').value)
        self.max_vy = float(self.get_parameter('max_vy').value)
        self.max_wz = float(self.get_parameter('max_wz').value)
        self.k_xy = float(self.get_parameter('k_xy').value)
        self.k_yaw = float(self.get_parameter('k_yaw').value)
        self.face_path = bool(self.get_parameter('face_path').value)
        control_rate = float(self.get_parameter('control_rate').value)

        cmd_vel_topic = str(self.get_parameter('cmd_vel_topic').value)
        plan_topic = str(self.get_parameter('plan_topic').value)
        planner_service = str(self.get_parameter('planner_service').value)

        self.costmap_topic = str(self.get_parameter('costmap_topic').value)
        self.dwa_sim_time = float(self.get_parameter('dwa_sim_time').value)
        self.dwa_dt = float(self.get_parameter('dwa_dt').value)
        self.vx_samples = int(self.get_parameter('vx_samples').value)
        self.vy_samples = int(self.get_parameter('vy_samples').value)
        self.wz_samples = int(self.get_parameter('wz_samples').value)

        self.max_acc_v = float(self.get_parameter('max_acc_v').value)
        self.max_acc_wz = float(self.get_parameter('max_acc_wz').value)
        self.allow_reverse = bool(self.get_parameter('allow_reverse').value)

        self.path_weight = float(self.get_parameter('path_weight').value)
        self.goal_weight = float(self.get_parameter('goal_weight').value)
        self.heading_weight = float(self.get_parameter('heading_weight').value)
        self.obstacle_weight = float(self.get_parameter('obstacle_weight').value)
        self.smooth_weight = float(self.get_parameter('smooth_weight').value)
        self.speed_weight = float(self.get_parameter('speed_weight').value)

        self.control_dt = 1.0 / max(control_rate, 1.0)
        self.prev_cmd = (0.0, 0.0, 0.0)
        self.costmap = None

        self.cmd_pub = self.create_publisher(Twist, cmd_vel_topic, 10)
        self.plan_pub = self.create_publisher(Path, plan_topic, 1)
        self.goal_sub = self.create_subscription(PoseStamped, '/goal_pose', self.goal_cb, 1)
        self.costmap_sub = self.create_subscription(
            OccupancyGrid,
            self.costmap_topic,
            self.costmap_cb,
            1
        )
        self.dynamic_avoidance_mode = str(
            self.get_parameter('dynamic_avoidance_mode').value
        ).lower()
        
        self.plan_client = self.create_client(GetPlan, planner_service)

        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        # 动态避障层
        self.dynamic_layer = DynamicObstacleLayer(self, self.robot_frame)
        self.local_avoidance_planner = LocalAvoidancePlanner(self)
        self.local_avoidance_path: List[Point2D] = []
        self.local_avoidance_active = False
        self.local_avoidance_last_time = None
        # PID 控制器，保留 DWA 的同时可以通过 controller_type 切换
        self.pid_controller = PIDPathController(self)

        self.global_path: List[Point2D] = []
        self.goal_pose: Optional[PoseStamped] = None
        self.waiting_for_plan = False

        self.create_timer(1.0 / max(control_rate, 1.0), self.control_loop)

        self.get_logger().info(
            f'Local navigator ready. TF: {self.global_frame}->{self.robot_frame}, '
            f'cmd_vel={cmd_vel_topic}, planner={planner_service}'
        )

    def get_robot_pose(self) -> Optional[Pose2D]:
        try:
            trans = self.tf_buffer.lookup_transform(
                self.global_frame,
                self.robot_frame,
                Time(),
                timeout=rclpy.duration.Duration(seconds=0.05),
            )
        except Exception as exc:
            self.get_logger().warn(f'No TF {self.global_frame}->{self.robot_frame}: {exc}', throttle_duration_sec=1.0)
            return None

        x = trans.transform.translation.x
        y = trans.transform.translation.y
        yaw = yaw_from_quaternion(trans.transform.rotation)
        return x, y, yaw

    def goal_cb(self, msg: PoseStamped) -> None:
        robot_pose = self.get_robot_pose()
        if robot_pose is None:
            self.publish_stop()
            self.get_logger().warn('Goal received, but robot pose is unavailable. Ignore this goal for safety.')
            return

        if not self.plan_client.wait_for_service(timeout_sec=0.2):
            self.publish_stop()
            self.get_logger().error('A* planner service is not available.')
            return

        start = PoseStamped()
        start.header.frame_id = self.global_frame
        start.header.stamp = self.get_clock().now().to_msg()
        start.pose.position.x = robot_pose[0]
        start.pose.position.y = robot_pose[1]
        start.pose.orientation.w = 1.0

        goal = msg
        if not goal.header.frame_id:
            goal.header.frame_id = self.global_frame

        req = GetPlan.Request()
        req.start = start
        req.goal = goal
        req.tolerance = self.goal_tolerance

        self.goal_pose = goal
        self.waiting_for_plan = True
        self.global_path = []
        self.publish_stop()
        self.pid_controller.reset()

        future = self.plan_client.call_async(req)
        future.add_done_callback(self.plan_res_cb)
        self.get_logger().info(f'Goal accepted: ({goal.pose.position.x:.2f}, {goal.pose.position.y:.2f})')

    def plan_res_cb(self, future) -> None:
        self.waiting_for_plan = False

        if future.exception() is not None:
            self.publish_stop()
            self.get_logger().error(f'Planning failed: {future.exception()}')
            return

        res = future.result()
        if res is None or not res.plan.poses:
            self.publish_stop()
            self.get_logger().warn('Planner returned empty path.')
            return

        self.global_path = [(p.pose.position.x, p.pose.position.y) for p in res.plan.poses]
        self.plan_pub.publish(res.plan)
        self.get_logger().info(f'Got global path with {len(self.global_path)} points.')

    def prune_passed_waypoints(self, robot_x: float, robot_y: float) -> None:
        while len(self.global_path) > 1:
            wx, wy = self.global_path[0]
            if math.hypot(wx - robot_x, wy - robot_y) < self.waypoint_tolerance:
                self.global_path.pop(0)
            else:
                break

    def choose_target(self, robot_x: float, robot_y: float) -> Optional[Point2D]:
        if not self.global_path:
            return None

        for wx, wy in self.global_path:
            if math.hypot(wx - robot_x, wy - robot_y) >= self.lookahead_distance:
                return wx, wy
        return self.global_path[-1]
    
    def choose_target_from_path(
        self,
        path: List[Point2D],
        robot_x: float,
        robot_y: float
    ) -> Optional[Point2D]:
        if not path:
            return None

        for wx, wy in path:
            if math.hypot(wx - robot_x, wy - robot_y) >= self.lookahead_distance:
                return wx, wy
        return path[-1]

    def prune_path(self, path: List[Point2D], robot_x: float, robot_y: float) -> List[Point2D]:
        while len(path) > 1:
            wx, wy = path[0]
            if math.hypot(wx - robot_x, wy - robot_y) < self.waypoint_tolerance:
                path.pop(0)
            else:
                break
        return path

    def publish_path_points(self, points: List[Point2D]) -> None:
        msg = Path()
        msg.header.frame_id = self.global_frame
        msg.header.stamp = self.get_clock().now().to_msg()

        for x, y in points:
            p = PoseStamped()
            p.header = msg.header
            p.pose.position.x = float(x)
            p.pose.position.y = float(y)
            p.pose.orientation.w = 1.0
            msg.poses.append(p)

        self.plan_pub.publish(msg)

    def path_point_is_free(self, x: float, y: float) -> bool:
        """
        Optional static costmap check for local detour waypoint.
        """
        if self.costmap is None:
            return True

        occ = self.costmap_value(x, y)
        return occ <= 50

    def detour_is_free(self, detour: List[Point2D]) -> bool:
        if not detour:
            return False
        return all(self.path_point_is_free(x, y) for x, y in detour)

    def clear_local_avoidance(self) -> None:
        self.local_avoidance_path = []
        self.local_avoidance_active = False
        self.local_avoidance_last_time = None

    def update_local_avoidance_path(
        self,
        robot_pose: Pose2D,
        base_target: Optional[Point2D],
    ) -> None:
        """
        Generate or clear local avoidance path according to current dynamic obstacle state.
        """
        if self.dynamic_avoidance_mode != 'local_replan':
            self.clear_local_avoidance()
            return

        if not self.dynamic_layer.enabled or not self.dynamic_layer.is_fresh():
            self.clear_local_avoidance()
            return

        front_obstacle = self.local_avoidance_planner.has_front_obstacle(
            self.dynamic_layer.local_points
        )

        now = self.get_clock().now()

        # If no obstacle and local avoidance is active, allow returning to global path.
        if not front_obstacle:
            self.clear_local_avoidance()
            return

        # Avoid regenerating every frame.
        if self.local_avoidance_active and self.local_avoidance_last_time is not None:
            age = (now - self.local_avoidance_last_time).nanoseconds * 1e-9
            if age < self.local_avoidance_planner.hold_sec and self.local_avoidance_path:
                return

        detour = self.local_avoidance_planner.make_detour(
            robot_pose,
            self.dynamic_layer.local_points,
            base_target,
        )

        # Try generated side first.
        if not self.detour_is_free(detour):
            # Try the opposite side once.
            old_side = self.local_avoidance_planner.prefer_side
            if old_side == 'left':
                self.local_avoidance_planner.prefer_side = 'right'
            elif old_side == 'right':
                self.local_avoidance_planner.prefer_side = 'left'
            else:
                # auto 模式下，简单切换为 right 再试一次
                self.local_avoidance_planner.prefer_side = 'right'

            detour = self.local_avoidance_planner.make_detour(
                robot_pose,
                self.dynamic_layer.local_points,
                base_target,
            )

            self.local_avoidance_planner.prefer_side = old_side

        if self.detour_is_free(detour):
            self.local_avoidance_path = detour
            self.local_avoidance_active = True
            self.local_avoidance_last_time = now
            self.get_logger().warn(
                f'Local dynamic avoidance path generated with {len(detour)} waypoints.',
                throttle_duration_sec=1.0,
            )
        else:
            # If both sides fail, fall back to stop for safety.
            self.local_avoidance_path = []
            self.local_avoidance_active = False
            self.get_logger().warn(
                'Local dynamic avoidance failed. No safe detour found.',
                throttle_duration_sec=1.0,
            )

    def costmap_cb(self, msg: OccupancyGrid) -> None:
        self.costmap = msg

    def sample_range(self, lo: float, hi: float, n: int):
        if n <= 1:
            return [(lo + hi) * 0.5]
        step = (hi - lo) / float(n - 1)
        return [lo + i * step for i in range(n)]

    def world_to_costmap(self, wx: float, wy: float):
        if self.costmap is None:
            return None

        info = self.costmap.info
        gx = int((wx - info.origin.position.x) / info.resolution)
        gy = int((wy - info.origin.position.y) / info.resolution)

        if gx < 0 or gy < 0 or gx >= info.width or gy >= info.height:
            return None

        return gx, gy

    def costmap_value(self, wx: float, wy: float) -> int:
        if self.costmap is None:
            return 0

        idx = self.world_to_costmap(wx, wy)
        if idx is None:
            return 100

        gx, gy = idx
        value = self.costmap.data[gy * self.costmap.info.width + gx]
        if value < 0:
            return 50
        return int(value)

    def simulate_traj(self, pose: Pose2D, cmd):
        x, y, yaw = pose
        vx, vy, wz = cmd
        traj = []

        t = 0.0
        while t < self.dwa_sim_time:
            # body-frame velocity -> map-frame velocity
            x_dot = math.cos(yaw) * vx - math.sin(yaw) * vy
            y_dot = math.sin(yaw) * vx + math.cos(yaw) * vy

            x += x_dot * self.dwa_dt
            y += y_dot * self.dwa_dt
            yaw = normalize_angle(yaw + wz * self.dwa_dt)

            traj.append((x, y, yaw))
            t += self.dwa_dt

        return traj

    def min_dist_to_path(self, x: float, y: float) -> float:
        if not self.global_path:
            return 999.0
        return min(math.hypot(px - x, py - y) for px, py in self.global_path)

    def obstacle_cost(self, traj) -> float:
        if self.costmap is None:
            return 0.0

        max_cost = 0.0

        for x, y, _ in traj:
            occ = self.costmap_value(x, y)

            # inflated costmap 中 >50 基本视为不可通行
            if occ > 50:
                return float('inf')

            max_cost = max(max_cost, occ / 100.0)

        return max_cost

    def score_traj(self, robot_pose: Pose2D, cmd, target: Point2D) -> float:
        traj = self.simulate_traj(robot_pose, cmd)
        if not traj:
            return float('inf')

        obs_cost = self.obstacle_cost(traj)
        if math.isinf(obs_cost):
            return float('inf')

        dyn_cost = self.dynamic_layer.trajectory_cost(traj)
        if math.isinf(dyn_cost):
            return float('inf')

        end_x, end_y, end_yaw = traj[-1]
        goal_x, goal_y = self.global_path[-1]

        path_cost = self.min_dist_to_path(end_x, end_y)
        goal_cost = math.hypot(goal_x - end_x, goal_y - end_y)

        target_x, target_y = target
        target_yaw = math.atan2(target_y - end_y, target_x - end_x)
        heading_cost = abs(normalize_angle(target_yaw - end_yaw))

        pvx, pvy, pwz = self.prev_cmd
        vx, vy, wz = cmd
        smooth_cost = math.hypot(vx - pvx, vy - pvy) + abs(wz - pwz)

        speed = math.hypot(vx, vy)

        total = (
            self.path_weight * path_cost +
            self.goal_weight * goal_cost +
            self.heading_weight * heading_cost +
            self.obstacle_weight * obs_cost +
            self.dynamic_layer.weight * dyn_cost +
            self.smooth_weight * smooth_cost -
            self.speed_weight * speed
        )

        return total

    def dwa_control(self, robot_pose: Pose2D, target: Point2D):
        pvx, pvy, pwz = self.prev_cmd

        vx_min = max(-self.max_vx, pvx - self.max_acc_v * self.control_dt)
        vx_max = min(self.max_vx, pvx + self.max_acc_v * self.control_dt)

        if not self.allow_reverse:
            vx_min = max(0.0, vx_min)

        vy_min = max(-self.max_vy, pvy - self.max_acc_v * self.control_dt)
        vy_max = min(self.max_vy, pvy + self.max_acc_v * self.control_dt)

        wz_min = max(-self.max_wz, pwz - self.max_acc_wz * self.control_dt)
        wz_max = min(self.max_wz, pwz + self.max_acc_wz * self.control_dt)

        best_cmd = (0.0, 0.0, 0.0)
        best_score = float('inf')

        vx_list = self.sample_range(vx_min, vx_max, self.vx_samples)
        vy_list = self.sample_range(vy_min, vy_max, self.vy_samples)
        wz_list = self.sample_range(wz_min, wz_max, self.wz_samples)

        for vx in vx_list:
            for vy in vy_list:
                for wz in wz_list:
                    cmd = (vx, vy, wz)
                    score = self.score_traj(robot_pose, cmd, target)
                    if score < best_score:
                        best_score = score
                        best_cmd = cmd

        if math.isinf(best_score):
            return 0.0, 0.0, 0.0

        return best_cmd
    
    def control_loop(self) -> None:
        if self.waiting_for_plan:
            self.publish_stop()
            return

        if not self.global_path:
            return

        robot_pose = self.get_robot_pose()
        if robot_pose is None:
            self.publish_stop()
            return

        rx, ry, yaw = robot_pose

        # 1. 更新动态障碍物层
        self.dynamic_layer.update_map_points(robot_pose)

        # 2. 根据动态避障模式处理障碍物
        if self.dynamic_avoidance_mode == 'stop':
            # 停车避障模式：检测到近距离障碍物就停
            self.clear_local_avoidance()

            if self.dynamic_layer.should_emergency_stop():
                self.publish_stop()
                self.get_logger().warn(
                    "Dynamic obstacle emergency stop.",
                    throttle_duration_sec=1.0,
                )
                return

        elif self.dynamic_avoidance_mode == 'local_replan':
            # 局部绕行模式：先尝试生成临时局部路径
            base_target = self.choose_target(rx, ry)
            self.update_local_avoidance_path(robot_pose, base_target)

            # 如果障碍物已经很近，但局部绕行路径生成失败，则停车兜底
            if self.dynamic_layer.should_emergency_stop() and not self.local_avoidance_active:
                self.publish_stop()
                self.get_logger().warn(
                    "Dynamic obstacle too close, and no local detour found. Stop.",
                    throttle_duration_sec=1.0,
                )
                return

        elif self.dynamic_avoidance_mode == 'off':
            # 不使用动态避障
            self.clear_local_avoidance()

        else:
            self.get_logger().warn(
                f"Unknown dynamic_avoidance_mode={self.dynamic_avoidance_mode}, "
                "use off/stop/local_replan.",
                throttle_duration_sec=2.0,
            )
            self.clear_local_avoidance()

        # 3. 修剪已经走过的全局路径点
        self.prune_passed_waypoints(rx, ry)

        # 4. 判断是否到达最终目标点
        final_x, final_y = self.global_path[-1]
        if math.hypot(final_x - rx, final_y - ry) < self.goal_tolerance:
            self.global_path = []
            self.clear_local_avoidance()
            self.publish_stop()
            self.get_logger().info('Goal reached. Stop.')
            return

        # 5. 决定当前要跟踪哪条路径
        #    local_replan 模式下，先跟踪局部绕行路径；
        #    绕行路径走完后，自动回到全局路径。
        if self.local_avoidance_active and self.local_avoidance_path:
            self.local_avoidance_path = self.prune_path(
                self.local_avoidance_path,
                rx,
                ry,
            )

            if not self.local_avoidance_path:
                # 局部绕行路径已经走完，恢复全局路径
                self.clear_local_avoidance()
                active_path = self.global_path
            else:
                # 当前跟踪路径 = 局部绕行路径 + 原全局路径
                active_path = self.local_avoidance_path + self.global_path

        else:
            active_path = self.global_path

        # 6. 从当前 active_path 中选择 lookahead 目标点
        target = self.choose_target_from_path(active_path, rx, ry)
        if target is None:
            self.publish_stop()
            return

        # 7. 发布当前实际跟踪路径，方便 RViz 观察
        self.publish_path_points(active_path)

        # 8. 根据控制器类型生成速度
        if self.controller_type == 'pid':
            vx, vy, wz = self.pid_controller.compute(
                robot_pose,
                self.global_path,   # 这里仍然传全局路径，用于判断最终目标
                target,             # 这里传 active_path 选出来的当前目标点
                self.control_dt,
            )

        elif self.controller_type == 'dwa':
            vx, vy, wz = self.dwa_control(robot_pose, target)
            self.prev_cmd = (vx, vy, wz)

        else:
            self.get_logger().error(
                f"Unknown controller_type={self.controller_type}. Use 'pid' or 'dwa'.",
                throttle_duration_sec=1.0,
            )
            self.publish_stop()
            return

        # 9. FW-mid 当前 4T4D 档只使用 vx + wz，不使用 vy
        vy = 0.0

        self.publish_cmd(vx, vy, wz)

    def publish_cmd(self, vx: float, vy: float, wz: float) -> None:
        msg = Twist()
        msg.linear.x = float(vx)
        msg.linear.y = float(vy)
        msg.angular.z = float(wz)
        self.cmd_pub.publish(msg)

    def publish_stop(self) -> None:
        self.prev_cmd = (0.0, 0.0, 0.0)
        if hasattr(self, 'pid_controller'):
            self.pid_controller.reset()
        self.cmd_pub.publish(Twist())


def main(args=None) -> None:
    rclpy.init(args=args)
    node = LocalNavigator()
    try:
        rclpy.spin(node)
    finally:
        node.publish_stop()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
