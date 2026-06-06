#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
PID path follower with dynamic obstacle avoidance for FW-mid 4T4D chassis.

Input:
  /goal_pose from RViz
  TF: map -> robot_frame

Output:
  /cmd_vel geometry_msgs/Twist (vx + wz only)
"""

import math
from typing import List, Optional

import rclpy
from rclpy.node import Node
from rclpy.time import Time

from geometry_msgs.msg import PoseStamped, Twist
from nav_msgs.msg import Path, OccupancyGrid
from nav_msgs.srv import GetPlan

from common_utils import (
    clamp, normalize_angle, yaw_from_quaternion,
    Point2D, Pose2D, body_to_map, map_to_body,
)
from controller import PIDPathController
from local_planner.dynamic_obstacle_layer import DynamicObstacleLayer
from local_planner.local_avoidance_planner import LocalAvoidancePlanner

import tf2_ros


class PathFollower(Node):
    def __init__(self) -> None:
        super().__init__('path_follower_node')

        # ── TF ──
        self.declare_parameter('global_frame', 'map')
        self.declare_parameter('robot_frame', 'base_link')

        # ── Topics & services ──
        self.declare_parameter('cmd_vel_topic', '/cmd_vel')
        self.declare_parameter('plan_topic', '/local_planner/global_plan')
        self.declare_parameter('planner_service', '/astar_planner_node/get_plan')
        self.declare_parameter('costmap_topic', '/astar_planner_node/costmap')

        # ── Path following ──
        self.declare_parameter('control_rate', 10.0)
        self.declare_parameter('lookahead_distance', 0.5)
        self.declare_parameter('waypoint_tolerance', 0.15)
        self.declare_parameter('goal_tolerance', 0.20)
        self.declare_parameter('max_vx', 0.25)
        self.declare_parameter('max_vy', 0.25)       # always overridden to 0 for 4T4D
        self.declare_parameter('max_wz', 0.60)

        # ── Dynamic avoidance ──
        self.declare_parameter('dynamic_avoidance_mode', 'local_replan')  # off / stop / local_replan
        self.declare_parameter('avoid_far_x', 0.90)
        self.declare_parameter('avoid_near_x', 0.55)
        self.declare_parameter('avoid_critical_x', 0.40)
        self.declare_parameter('avoid_turn_yaw_thresh', 0.32)
        self.declare_parameter('local_replan_clear_delay_sec', 1.0)
        self.declare_parameter('local_replan_update_period', 1.0)
        self.declare_parameter('local_replan_min_update_dist', 0.35)

        # ── Read parameters ──
        self.global_frame = str(self.get_parameter('global_frame').value)
        self.robot_frame = str(self.get_parameter('robot_frame').value)
        self.lookahead_distance = float(self.get_parameter('lookahead_distance').value)
        self.waypoint_tolerance = float(self.get_parameter('waypoint_tolerance').value)
        self.goal_tolerance = float(self.get_parameter('goal_tolerance').value)
        self.max_vx = float(self.get_parameter('max_vx').value)
        self.max_wz = float(self.get_parameter('max_wz').value)
        control_rate = float(self.get_parameter('control_rate').value)

        cmd_vel_topic = str(self.get_parameter('cmd_vel_topic').value)
        plan_topic = str(self.get_parameter('plan_topic').value)
        planner_service = str(self.get_parameter('planner_service').value)
        costmap_topic = str(self.get_parameter('costmap_topic').value)

        self.avoid_far_x = float(self.get_parameter('avoid_far_x').value)
        self.avoid_near_x = float(self.get_parameter('avoid_near_x').value)
        self.avoid_critical_x = float(self.get_parameter('avoid_critical_x').value)
        self.avoid_turn_yaw_thresh = float(self.get_parameter('avoid_turn_yaw_thresh').value)
        self.local_replan_clear_delay_sec = float(
            self.get_parameter('local_replan_clear_delay_sec').value
        )
        self.local_replan_update_period = float(
            self.get_parameter('local_replan_update_period').value
        )
        self.local_replan_min_update_dist = float(
            self.get_parameter('local_replan_min_update_dist').value
        )

        self.dynamic_avoidance_mode = str(
            self.get_parameter('dynamic_avoidance_mode').value
        ).lower()

        # ── State ──
        self.control_dt = 1.0 / max(control_rate, 1.0)
        self.costmap = None
        self.global_path: List[Point2D] = []
        self.goal_pose: Optional[PoseStamped] = None
        self.waiting_for_plan = False

        self.avoidance_state = 'normal'  # normal / detour / turn_only / wait
        self.last_obstacle_time = None
        self.avoid_side = 1             # +1 or -1
        self.avoid_side_lock_until = None

        # ── ROS interfaces ──
        self.cmd_pub = self.create_publisher(Twist, cmd_vel_topic, 10)
        self.plan_pub = self.create_publisher(Path, plan_topic, 1)
        self.goal_sub = self.create_subscription(PoseStamped, '/goal_pose', self.goal_cb, 1)
        self.costmap_sub = self.create_subscription(
            OccupancyGrid, costmap_topic, self.costmap_cb, 1
        )
        self.plan_client = self.create_client(GetPlan, planner_service)

        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        # ── Sub-modules ──
        self.dynamic_layer = DynamicObstacleLayer(self, self.robot_frame)
        self.local_avoidance_planner = LocalAvoidancePlanner(self)
        self.pid_controller = PIDPathController(self)

        self.local_avoidance_path: List[Point2D] = []
        self.local_avoidance_active = False
        self.local_avoidance_last_time = None
        self.local_avoidance_last_obstacle_time = None
        self.local_avoidance_last_update_time = None

        self.create_timer(self.control_dt, self.control_loop)

        self.get_logger().info(
            f'Path follower ready. TF: {self.global_frame}->{self.robot_frame}, '
            f'cmd_vel={cmd_vel_topic}, planner={planner_service}'
        )

    # ───────────────────── TF / pose helpers ─────────────────────

    def get_robot_pose(self) -> Optional[Pose2D]:
        try:
            trans = self.tf_buffer.lookup_transform(
                self.global_frame, self.robot_frame, Time(),
                timeout=rclpy.duration.Duration(seconds=0.05),
            )
        except Exception as exc:
            self.get_logger().warn(
                f'No TF {self.global_frame}->{self.robot_frame}: {exc}',
                throttle_duration_sec=1.0,
            )
            return None
        x = trans.transform.translation.x
        y = trans.transform.translation.y
        yaw = yaw_from_quaternion(trans.transform.rotation)
        return x, y, yaw

    # ───────────────────── Goal / plan callbacks ─────────────────────

    def goal_cb(self, msg: PoseStamped) -> None:
        robot_pose = self.get_robot_pose()
        if robot_pose is None:
            self.publish_stop()
            self.get_logger().warn('Goal received but robot pose unavailable.')
            return
        if not self.plan_client.wait_for_service(timeout_sec=0.2):
            self.publish_stop()
            self.get_logger().error('A* planner service not available.')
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
        self.get_logger().info(
            f'Goal accepted: ({goal.pose.position.x:.2f}, {goal.pose.position.y:.2f})'
        )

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

    # ───────────────────── Path manipulation ─────────────────────

    def prune_global_path_to_nearest(self, robot_x: float, robot_y: float) -> None:
        """After a local detour, reconnect to the nearest global path point."""
        if len(self.global_path) < 2:
            return
        best_i = 0
        best_d = float('inf')
        for i, (wx, wy) in enumerate(self.global_path):
            d = math.hypot(wx - robot_x, wy - robot_y)
            if d < best_d:
                best_d = d
                best_i = i
        if best_i > 0 and best_d < 1.0:
            self.global_path = self.global_path[best_i:]
            self.get_logger().info(
                f'Rejoin global path at index {best_i}, dist={best_d:.2f} m.'
            )

    def choose_target_from_path(
        self, path: List[Point2D], robot_x: float, robot_y: float
    ) -> Optional[Point2D]:
        if not path:
            return None
        for wx, wy in path:
            if math.hypot(wx - robot_x, wy - robot_y) >= self.lookahead_distance:
                return wx, wy
        return path[-1]

    def prune_path(
        self, path: List[Point2D], robot_x: float, robot_y: float
    ) -> List[Point2D]:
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

    # ───────────────────── Dynamic avoidance helpers ─────────────────────

    def clear_local_avoidance(self) -> None:
        self.local_avoidance_path = []
        self.local_avoidance_active = False
        self.local_avoidance_last_time = None
        self.local_avoidance_last_obstacle_time = None
        self.local_avoidance_last_update_time = None

    def local_path_changed_enough(self, new_path: List[Point2D]) -> bool:
        if not self.local_avoidance_path:
            return True
        if not new_path:
            return False
        old_first = self.local_avoidance_path[0]
        new_first = new_path[0]
        old_last = self.local_avoidance_path[-1]
        new_last = new_path[-1]
        d_first = math.hypot(old_first[0] - new_first[0], old_first[1] - new_first[1])
        d_last = math.hypot(old_last[0] - new_last[0], old_last[1] - new_last[1])
        return max(d_first, d_last) >= self.local_replan_min_update_dist

    def path_point_is_free(self, x: float, y: float) -> bool:
        if self.costmap is None:
            return True
        occ = self.costmap_value(x, y)
        return occ <= 50

    def detour_is_free(self, detour: List[Point2D]) -> bool:
        if not detour:
            return False
        return all(self.path_point_is_free(x, y) for x, y in detour)

    def update_local_avoidance_path(
        self, robot_pose: Pose2D, base_target: Optional[Point2D]
    ) -> None:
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

        if not front_obstacle:
            self.clear_local_avoidance()
            return

        if self.local_avoidance_active and self.local_avoidance_last_time is not None:
            age = (now - self.local_avoidance_last_time).nanoseconds * 1e-9
            if age < self.local_avoidance_planner.hold_sec and self.local_avoidance_path:
                return

        detour = self.local_avoidance_planner.make_detour(
            robot_pose, self.dynamic_layer.local_points, base_target,
        )

        # Try generated side first; if blocked, try opposite side.
        if not self.detour_is_free(detour):
            old_side = self.local_avoidance_planner.prefer_side
            if old_side == 'left':
                self.local_avoidance_planner.prefer_side = 'right'
            elif old_side == 'right':
                self.local_avoidance_planner.prefer_side = 'left'
            else:
                self.local_avoidance_planner.prefer_side = 'right'
            detour = self.local_avoidance_planner.make_detour(
                robot_pose, self.dynamic_layer.local_points, base_target,
            )
            self.local_avoidance_planner.prefer_side = old_side

        if self.detour_is_free(detour):
            self.local_avoidance_path = detour
            self.local_avoidance_active = True
            self.local_avoidance_last_time = now
            self.get_logger().warn(
                f'Local detour generated with {len(detour)} waypoints.',
                throttle_duration_sec=1.0,
            )
        else:
            self.local_avoidance_path = []
            self.local_avoidance_active = False
            self.get_logger().warn(
                'Local avoidance failed — no safe detour found.',
                throttle_duration_sec=1.0,
            )

    # ───────────────────── Costmap helpers ─────────────────────

    def costmap_cb(self, msg: OccupancyGrid) -> None:
        self.costmap = msg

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

    # ───────────────────── Obstacle info ─────────────────────

    def get_front_obstacle_info(self):
        """Return (has_obs, min_x, mean_y) based on dynamic_layer.local_points."""
        if not self.dynamic_layer.enabled or not self.dynamic_layer.is_fresh():
            return False, float('inf'), 0.0
        pts = []
        for x, y in self.dynamic_layer.local_points:
            if 0.0 <= x <= self.avoid_far_x and abs(y) <= 0.55:
                pts.append((x, y))
        if len(pts) < 5:
            return False, float('inf'), 0.0
        min_x = min(x for x, _ in pts)
        mean_y = sum(y for _, y in pts) / len(pts)
        return True, min_x, mean_y

    def make_turn_only_target(self, robot_pose: Pose2D, side: float) -> Point2D:
        """Generate a target point in map frame for in-place turning."""
        bx = 0.80
        by = side * 0.80
        return body_to_map(robot_pose, (bx, by))

    # ───────────────────── Main control loop ─────────────────────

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

        # 1. Update dynamic obstacle layer (body → map)
        self.dynamic_layer.update_map_points(robot_pose)

        # 2. Dynamic avoidance state machine
        if self.dynamic_avoidance_mode == 'stop':
            self.clear_local_avoidance()
            if self.dynamic_layer.should_emergency_stop():
                self.publish_stop()
                self.get_logger().warn(
                    'Dynamic obstacle emergency stop.', throttle_duration_sec=1.0,
                )
                return

        elif self.dynamic_avoidance_mode == 'local_replan':
            has_obs, obs_min_x, obs_mean_y = self.get_front_obstacle_info()

            if has_obs:
                self.last_obstacle_time = self.get_clock().now()
                if obs_mean_y > 0.05:
                    self.avoid_side = -1
                elif obs_mean_y < -0.05:
                    self.avoid_side = 1

                if obs_min_x <= self.avoid_critical_x:
                    self.avoidance_state = 'wait'
                    self.publish_stop()
                    self.get_logger().warn(
                        f'Obstacle too close ({obs_min_x:.2f} m). Stopping.',
                        throttle_duration_sec=1.0,
                    )
                    return
                elif obs_min_x <= self.avoid_near_x:
                    self.avoidance_state = 'turn_only'
                else:
                    self.avoidance_state = 'detour'
            else:
                if self.last_obstacle_time is not None:
                    age = (
                        self.get_clock().now() - self.last_obstacle_time
                    ).nanoseconds * 1e-9
                    if age < self.local_replan_clear_delay_sec:
                        pass  # hold state to avoid oscillation
                    else:
                        self.avoidance_state = 'normal'
                        self.clear_local_avoidance()
                else:
                    self.avoidance_state = 'normal'
                    self.clear_local_avoidance()

            if self.avoidance_state == 'detour':
                base_target = self.choose_target_from_path(self.global_path, rx, ry)
                self.update_local_avoidance_path(robot_pose, base_target)
                if (
                    self.dynamic_layer.should_emergency_stop()
                    and not self.local_avoidance_active
                ):
                    self.publish_stop()
                    self.get_logger().warn(
                        'Obstacle too close and no detour found. Stopping.',
                        throttle_duration_sec=1.0,
                    )
                    return
            elif self.avoidance_state == 'turn_only':
                self.clear_local_avoidance()

        elif self.dynamic_avoidance_mode == 'off':
            self.clear_local_avoidance()
        else:
            self.get_logger().warn(
                f'Unknown dynamic_avoidance_mode={self.dynamic_avoidance_mode}.',
                throttle_duration_sec=2.0,
            )
            self.clear_local_avoidance()

        # 3. Prune passed waypoints from global path
        self.prune_path(self.global_path, rx, ry)

        # 4. Check goal reached
        final_x, final_y = self.global_path[-1]
        if math.hypot(final_x - rx, final_y - ry) < self.goal_tolerance:
            self.global_path = []
            self.clear_local_avoidance()
            self.publish_stop()
            self.get_logger().info('Goal reached.')
            return

        # 5. Select active path and target
        if self.avoidance_state == 'turn_only':
            target = self.make_turn_only_target(robot_pose, self.avoid_side)
            active_path = [target]
            self.publish_path_points(active_path)

        elif self.local_avoidance_active and self.local_avoidance_path:
            self.local_avoidance_path = self.prune_path(
                self.local_avoidance_path, rx, ry,
            )
            if not self.local_avoidance_path:
                self.clear_local_avoidance()
                self.prune_global_path_to_nearest(rx, ry)
                active_path = self.global_path
            else:
                active_path = self.local_avoidance_path + self.global_path
            target = self.choose_target_from_path(active_path, rx, ry)
            self.publish_path_points(active_path)

        else:
            active_path = self.global_path
            target = self.choose_target_from_path(active_path, rx, ry)
            self.publish_path_points(active_path)

        if target is None:
            self.publish_stop()
            return

        # 6. PID control
        vx, vy, wz = self.pid_controller.compute(
            robot_pose, self.global_path, target, self.control_dt,
        )

        if self.avoidance_state == 'turn_only':
            vx = 0.0

        # FW-mid 4T4D: vx + wz only, vy always 0
        vy = 0.0
        self.publish_cmd(vx, vy, wz)

    # ───────────────────── Publishers ─────────────────────

    def publish_cmd(self, vx: float, vy: float, wz: float) -> None:
        msg = Twist()
        msg.linear.x = float(vx)
        msg.linear.y = float(vy)
        msg.angular.z = float(wz)
        self.cmd_pub.publish(msg)

    def publish_stop(self) -> None:
        self.pid_controller.reset()
        self.cmd_pub.publish(Twist())


def main(args=None) -> None:
    rclpy.init(args=args)
    node = PathFollower()
    try:
        rclpy.spin(node)
    finally:
        node.publish_stop()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
