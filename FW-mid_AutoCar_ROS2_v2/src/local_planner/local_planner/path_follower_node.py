#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
PID path follower with A* dynamic obstacle re-planning for FW-mid 4T4D chassis.

Input:
  /goal_pose from RViz
  TF: map -> robot_frame
  /fastlio2/body_cloud through DynamicObstacleLayer

Output:
  /cmd_vel geometry_msgs/Twist
  /local_planner/dynamic_obstacle_points geometry_msgs/PoseArray
"""

import math
from typing import List, Optional, Tuple

import rclpy
from rclpy.node import Node
from rclpy.time import Time

from geometry_msgs.msg import PoseStamped, Twist, PoseArray, Pose
from nav_msgs.msg import Path, OccupancyGrid
from nav_msgs.srv import GetPlan

from common_utils import (
    yaw_from_quaternion,
    Point2D,
    Pose2D,
)
from controller import PIDPathController, PurePursuitController
from local_planner.dynamic_obstacle_layer import DynamicObstacleLayer
from local_planner.path_processing import (
    PathPoint,
    path_to_ros_msg,
    poses_to_xy,
    process_path,
)

import tf2_ros


class PathFollower(Node):
    def __init__(self) -> None:
        super().__init__('path_follower_node')

        # ── TF ──
        self.declare_parameter('global_frame', 'map')
        self.declare_parameter('robot_frame', 'base_link')
        self.declare_parameter('planning_frame', 'base_link')

        # ── Topics & services ──
        self.declare_parameter('cmd_vel_topic', '/cmd_vel')
        self.declare_parameter('plan_topic', '/local_planner/global_plan')
        self.declare_parameter('planner_service', '/astar_planner_node/get_plan')
        self.declare_parameter('costmap_topic', '/astar_planner_node/costmap')
        self.declare_parameter('static_map_topic', '/astar_planner_node/map')

        # ── Path following ──
        self.declare_parameter('control_rate', 10.0)
        self.declare_parameter('lookahead_distance', 0.5)
        self.declare_parameter('waypoint_tolerance', 0.15)
        self.declare_parameter('goal_tolerance', 0.20)
        self.declare_parameter('tracking_controller', 'pid')

        # ── Path post-processing ──
        self.declare_parameter('path_enable_shortcut', True)
        self.declare_parameter('path_enable_smoothing', True)
        self.declare_parameter('path_resample_ds', 0.10)
        self.declare_parameter('path_smooth_weight_data', 0.20)
        self.declare_parameter('path_smooth_weight_smooth', 0.35)
        self.declare_parameter('path_smooth_max_iter', 80)
        self.declare_parameter('path_smooth_tolerance', 1e-4)
        self.declare_parameter('path_collision_check_step', 0.05)
        self.declare_parameter('path_occupied_threshold', 50)

        # ── New dynamic A* avoidance ──
        self.declare_parameter('dynamic_avoidance_mode', 'astar_replan')  # off / stop / astar_replan

        self.declare_parameter('dynamic_stop_distance', 0.50)
        self.declare_parameter('dynamic_detect_x_min', 0.0)
        self.declare_parameter('dynamic_detect_x_max', 2.0)
        self.declare_parameter('dynamic_detect_y_abs', 0.55)
        self.declare_parameter('dynamic_min_obstacle_points', 5)
        self.declare_parameter('dynamic_confirm_frames', 3)
        self.declare_parameter('dynamic_center_stable_dist', 0.25)
        self.declare_parameter('dynamic_exit_clearance', 0.30)
        self.declare_parameter('dynamic_static_filter_enabled', True)
        self.declare_parameter('dynamic_static_filter_radius', 0.18)
        self.declare_parameter('dynamic_static_filter_threshold', 50)

        self.declare_parameter('dynamic_history_window_sec', 10.0)
        self.declare_parameter('dynamic_history_publish_resolution', 0.10)
        self.declare_parameter('dynamic_history_max_publish_points', 1200)

        self.declare_parameter('dynamic_astar_replan_period', 1.0)
        self.declare_parameter('dynamic_obstacle_update_dist', 0.30)
        self.declare_parameter('dynamic_obstacle_points_topic', '/local_planner/dynamic_obstacle_points')
        self.declare_parameter('dynamic_keep_moving_during_replan', True)
        self.declare_parameter('dynamic_replan_slow_vx_limit', 0.08)
        self.declare_parameter('dynamic_replan_slow_wz_limit', 0.12)

        # ── Read parameters ──
        self.global_frame = str(self.get_parameter('global_frame').value)
        self.robot_frame = str(self.get_parameter('robot_frame').value)
        self.planning_frame = str(self.get_parameter('planning_frame').value)

        self.lookahead_distance = float(self.get_parameter('lookahead_distance').value)
        self.waypoint_tolerance = float(self.get_parameter('waypoint_tolerance').value)
        self.goal_tolerance = float(self.get_parameter('goal_tolerance').value)
        self.tracking_controller = str(
            self.get_parameter('tracking_controller').value
        ).strip().lower()
        if self.tracking_controller not in ('pure_pursuit', 'pid'):
            self.get_logger().warn(
                f'Unknown tracking_controller={self.tracking_controller}. '
                'Fallback to pid.'
            )
            self.tracking_controller = 'pid'

        self.path_enable_shortcut = bool(
            self.get_parameter('path_enable_shortcut').value
        )
        self.path_enable_smoothing = bool(
            self.get_parameter('path_enable_smoothing').value
        )
        self.path_resample_ds = float(self.get_parameter('path_resample_ds').value)
        self.path_smooth_weight_data = float(
            self.get_parameter('path_smooth_weight_data').value
        )
        self.path_smooth_weight_smooth = float(
            self.get_parameter('path_smooth_weight_smooth').value
        )
        self.path_smooth_max_iter = int(
            self.get_parameter('path_smooth_max_iter').value
        )
        self.path_smooth_tolerance = float(
            self.get_parameter('path_smooth_tolerance').value
        )
        self.path_collision_check_step = float(
            self.get_parameter('path_collision_check_step').value
        )
        self.path_occupied_threshold = int(
            self.get_parameter('path_occupied_threshold').value
        )

        control_rate = float(self.get_parameter('control_rate').value)

        cmd_vel_topic = str(self.get_parameter('cmd_vel_topic').value)
        plan_topic = str(self.get_parameter('plan_topic').value)
        planner_service = str(self.get_parameter('planner_service').value)
        costmap_topic = str(self.get_parameter('costmap_topic').value)
        static_map_topic = str(self.get_parameter('static_map_topic').value)

        self.dynamic_avoidance_mode = str(
            self.get_parameter('dynamic_avoidance_mode').value
        ).lower()

        self.dynamic_stop_distance = float(
            self.get_parameter('dynamic_stop_distance').value
        )
        self.dynamic_detect_x_min = float(
            self.get_parameter('dynamic_detect_x_min').value
        )
        self.dynamic_detect_x_max = float(
            self.get_parameter('dynamic_detect_x_max').value
        )
        self.dynamic_detect_y_abs = float(
            self.get_parameter('dynamic_detect_y_abs').value
        )
        self.dynamic_min_obstacle_points = int(
            self.get_parameter('dynamic_min_obstacle_points').value
        )
        self.dynamic_confirm_frames = max(
            1,
            int(self.get_parameter('dynamic_confirm_frames').value),
        )
        self.dynamic_center_stable_dist = float(
            self.get_parameter('dynamic_center_stable_dist').value
        )
        self.dynamic_exit_clearance = float(
            self.get_parameter('dynamic_exit_clearance').value
        )
        self.dynamic_static_filter_enabled = bool(
            self.get_parameter('dynamic_static_filter_enabled').value
        )
        self.dynamic_static_filter_radius = float(
            self.get_parameter('dynamic_static_filter_radius').value
        )
        self.dynamic_static_filter_threshold = int(
            self.get_parameter('dynamic_static_filter_threshold').value
        )

        self.dynamic_history_window_sec = float(
            self.get_parameter('dynamic_history_window_sec').value
        )
        self.dynamic_history_publish_resolution = float(
            self.get_parameter('dynamic_history_publish_resolution').value
        )
        self.dynamic_history_max_publish_points = int(
            self.get_parameter('dynamic_history_max_publish_points').value
        )

        self.dynamic_astar_replan_period = float(
            self.get_parameter('dynamic_astar_replan_period').value
        )
        self.dynamic_obstacle_update_dist = float(
            self.get_parameter('dynamic_obstacle_update_dist').value
        )
        self.dynamic_obstacle_points_topic = str(
            self.get_parameter('dynamic_obstacle_points_topic').value
        )
        self.dynamic_keep_moving_during_replan = bool(
            self.get_parameter('dynamic_keep_moving_during_replan').value
        )
        self.dynamic_replan_slow_vx_limit = float(
            self.get_parameter('dynamic_replan_slow_vx_limit').value
        )
        self.dynamic_replan_slow_wz_limit = float(
            self.get_parameter('dynamic_replan_slow_wz_limit').value
        )

        # ── State ──
        self.control_dt = 1.0 / max(control_rate, 1.0)

        self.costmap = None
        self.static_map = None
        self.global_path: List[PathPoint] = []
        self.goal_pose: Optional[PoseStamped] = None
        self.waiting_for_plan = False
        self.pending_plan_kind = 'normal'

        # normal / avoiding / wait
        self.avoidance_state = 'normal'

        # History item: (time_sec, x_map, y_map)
        self.dynamic_history: List[Tuple[float, float, float]] = []

        self.last_dynamic_replan_time: Optional[float] = None
        self.last_dynamic_obstacle_center: Optional[Point2D] = None
        self.candidate_obstacle_center: Optional[Point2D] = None
        self.candidate_obstacle_count = 0

        # ── ROS interfaces ──
        self.cmd_pub = self.create_publisher(Twist, cmd_vel_topic, 10)
        self.plan_pub = self.create_publisher(Path, plan_topic, 1)

        self.dynamic_points_pub = self.create_publisher(
            PoseArray,
            self.dynamic_obstacle_points_topic,
            1,
        )

        self.goal_sub = self.create_subscription(
            PoseStamped,
            '/goal_pose',
            self.goal_cb,
            1,
        )

        self.costmap_sub = self.create_subscription(
            OccupancyGrid,
            costmap_topic,
            self.costmap_cb,
            1,
        )

        self.static_map_sub = self.create_subscription(
            OccupancyGrid,
            static_map_topic,
            self.static_map_cb,
            1,
        )

        self.plan_client = self.create_client(GetPlan, planner_service)

        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        # ── Sub-modules ──
        self.dynamic_layer = DynamicObstacleLayer(self, self.robot_frame)
        self.pid_controller = PIDPathController(self)
        self.pure_pursuit_controller = PurePursuitController(self)

        self.create_timer(self.control_dt, self.control_loop)

        self.get_logger().info(
            f'Path follower ready. TF: {self.global_frame}->{self.robot_frame}, '
            f'planning_frame={self.planning_frame}, '
            f'cmd_vel={cmd_vel_topic}, planner={planner_service}, '
            f'dynamic_mode={self.dynamic_avoidance_mode}, '
            f'tracking_controller={self.tracking_controller}'
        )

    # ───────────────────── basic helpers ─────────────────────

    def now_sec(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def get_frame_pose(self, frame: str) -> Optional[Pose2D]:
        try:
            trans = self.tf_buffer.lookup_transform(
                self.global_frame,
                frame,
                Time(),
                timeout=rclpy.duration.Duration(seconds=0.05),
            )
        except Exception as exc:
            self.get_logger().warn(
                f'No TF {self.global_frame}->{frame}: {exc}',
                throttle_duration_sec=1.0,
            )
            return None

        x = trans.transform.translation.x
        y = trans.transform.translation.y
        yaw = yaw_from_quaternion(trans.transform.rotation)
        return x, y, yaw

    def get_robot_pose(self) -> Optional[Pose2D]:
        return self.get_frame_pose(self.robot_frame)

    def get_planning_pose(self, current_robot_pose: Optional[Pose2D] = None) -> Optional[Pose2D]:
        if self.planning_frame == self.robot_frame and current_robot_pose is not None:
            return current_robot_pose
        return self.get_frame_pose(self.planning_frame)

    def goal_xy(self) -> Optional[Point2D]:
        if self.goal_pose is None:
            return None
        return (
            float(self.goal_pose.pose.position.x),
            float(self.goal_pose.pose.position.y),
        )

    # ───────────────────── Goal / plan callbacks ─────────────────────

    def goal_cb(self, msg: PoseStamped) -> None:
        robot_pose = self.get_robot_pose()
        if robot_pose is None:
            self.publish_stop()
            self.get_logger().warn('Goal received but robot pose unavailable.')
            return

        goal = msg
        if not goal.header.frame_id:
            goal.header.frame_id = self.global_frame

        self.goal_pose = goal
        self.global_path = []
        self.waiting_for_plan = False
        self.avoidance_state = 'normal'

        self.clear_dynamic_history(publish=True)

        self.publish_stop()
        self.reset_controllers()

        ok = self.request_plan(robot_pose, kind='normal')
        if ok:
            self.get_logger().info(
                f'Goal accepted: '
                f'({goal.pose.position.x:.2f}, {goal.pose.position.y:.2f})'
            )

    def request_plan(self, robot_pose: Pose2D, kind: str) -> bool:
        if self.goal_pose is None:
            self.get_logger().warn('Cannot request plan: no goal_pose.')
            return False

        if not self.plan_client.wait_for_service(timeout_sec=0.2):
            self.publish_stop()
            self.get_logger().error('A* planner service not available.')
            return False

        planning_pose = self.get_planning_pose(robot_pose)
        if planning_pose is None:
            self.publish_stop()
            self.get_logger().warn(
                f'Cannot request plan: planning_frame={self.planning_frame} unavailable.'
            )
            return False

        start = PoseStamped()
        start.header.frame_id = self.global_frame
        start.header.stamp = self.get_clock().now().to_msg()
        start.pose.position.x = float(planning_pose[0])
        start.pose.position.y = float(planning_pose[1])
        start.pose.orientation.w = 1.0

        req = GetPlan.Request()
        req.start = start
        req.goal = self.goal_pose
        req.tolerance = self.goal_tolerance

        self.waiting_for_plan = True
        self.pending_plan_kind = kind

        future = self.plan_client.call_async(req)
        future.add_done_callback(lambda f, k=kind: self.plan_res_cb(f, k))

        return True

    def plan_res_cb(self, future, kind: str) -> None:
        self.waiting_for_plan = False

        if future.exception() is not None:
            self.publish_stop()
            self.get_logger().error(f'Planning failed: {future.exception()}')
            if kind == 'avoidance':
                self.avoidance_state = 'wait'
            return

        res = future.result()
        if res is None or not res.plan.poses:
            self.publish_stop()
            self.get_logger().warn(f'Planner returned empty path. kind={kind}')
            if kind == 'avoidance':
                self.avoidance_state = 'wait'
            return

        raw_points = poses_to_xy(res.plan)
        self.global_path = self.process_planned_path(raw_points)

        if not self.global_path:
            self.publish_stop()
            self.get_logger().warn(f'Path post-processing returned empty path. kind={kind}')
            if kind == 'avoidance':
                self.avoidance_state = 'wait'
            return

        self.publish_path_points(self.global_path)
        if kind != 'avoidance' or not self.dynamic_keep_moving_during_replan:
            self.reset_controllers()

        if kind == 'avoidance':
            self.avoidance_state = 'avoiding'
            self.get_logger().warn(
                f'Dynamic A* path accepted: raw={len(raw_points)}, '
                f'processed={len(self.global_path)} points.'
            )
        else:
            self.avoidance_state = 'normal'
            self.get_logger().info(
                f'Static A* path accepted: raw={len(raw_points)}, '
                f'processed={len(self.global_path)} points.'
            )

    # ───────────────────── Path helpers ─────────────────────

    def process_planned_path(self, raw_points: List[Point2D]) -> List[PathPoint]:
        checker = self.is_costmap_occupied if self.costmap is not None else None
        return process_path(
            raw_points,
            enable_shortcut=self.path_enable_shortcut,
            enable_smoothing=self.path_enable_smoothing,
            resample_ds=self.path_resample_ds,
            smooth_weight_data=self.path_smooth_weight_data,
            smooth_weight_smooth=self.path_smooth_weight_smooth,
            smooth_max_iter=self.path_smooth_max_iter,
            smooth_tolerance=self.path_smooth_tolerance,
            collision_check_step=self.path_collision_check_step,
            is_occupied=checker,
        )

    def choose_target_from_path(
        self,
        path: List[PathPoint],
        robot_x: float,
        robot_y: float,
    ) -> Optional[PathPoint]:
        if not path:
            return None

        for point in path:
            if math.hypot(point.x - robot_x, point.y - robot_y) >= self.lookahead_distance:
                return point

        return path[-1]

    def prune_path(
        self,
        path: List[PathPoint],
        robot_x: float,
        robot_y: float,
    ) -> List[PathPoint]:
        while len(path) > 1:
            point = path[0]
            if math.hypot(point.x - robot_x, point.y - robot_y) < self.waypoint_tolerance:
                path.pop(0)
            else:
                break
        return path

    def publish_path_points(self, points: List[PathPoint]) -> None:
        msg = path_to_ros_msg(
            points,
            self.global_frame,
            self.get_clock().now().to_msg(),
        )
        self.plan_pub.publish(msg)

    # ───────────────────── Dynamic obstacle history ─────────────────────

    def static_map_world_to_grid(self, wx: float, wy: float):
        if self.static_map is None:
            return None

        info = self.static_map.info
        res = float(info.resolution)
        if res <= 0.0:
            return None

        ox = float(info.origin.position.x)
        oy = float(info.origin.position.y)
        gx = int((wx - ox) / res)
        gy = int((wy - oy) / res)
        return gx, gy

    def static_map_in_bounds(self, gx: int, gy: int) -> bool:
        if self.static_map is None:
            return False

        return (
            0 <= gx < int(self.static_map.info.width)
            and 0 <= gy < int(self.static_map.info.height)
        )

    def is_static_map_occupied(self, wx: float, wy: float) -> bool:
        """
        Filter points already explained by the static 2D map.
        The global planner publishes this map in map frame with zero yaw.
        """
        if not self.dynamic_static_filter_enabled or self.static_map is None:
            return False

        grid = self.static_map_world_to_grid(wx, wy)
        if grid is None:
            return False

        gx, gy = grid
        if not self.static_map_in_bounds(gx, gy):
            return False

        res = max(float(self.static_map.info.resolution), 1e-3)
        radius_cells = int(math.ceil(self.dynamic_static_filter_radius / res))
        width = int(self.static_map.info.width)
        height = int(self.static_map.info.height)

        for yy in range(max(0, gy - radius_cells), min(height, gy + radius_cells + 1)):
            for xx in range(max(0, gx - radius_cells), min(width, gx + radius_cells + 1)):
                idx = yy * width + xx
                if idx >= len(self.static_map.data):
                    continue
                if int(self.static_map.data[idx]) >= self.dynamic_static_filter_threshold:
                    return True

        return False

    def costmap_world_to_grid(self, wx: float, wy: float):
        if self.costmap is None:
            return None

        info = self.costmap.info
        res = float(info.resolution)
        if res <= 0.0:
            return None

        ox = float(info.origin.position.x)
        oy = float(info.origin.position.y)
        gx = int((wx - ox) / res)
        gy = int((wy - oy) / res)
        return gx, gy

    def costmap_in_bounds(self, gx: int, gy: int) -> bool:
        if self.costmap is None:
            return False

        return (
            0 <= gx < int(self.costmap.info.width)
            and 0 <= gy < int(self.costmap.info.height)
        )

    def is_costmap_occupied(self, wx: float, wy: float) -> bool:
        if self.costmap is None:
            return False

        grid = self.costmap_world_to_grid(wx, wy)
        if grid is None:
            return True

        gx, gy = grid
        if not self.costmap_in_bounds(gx, gy):
            return True

        width = int(self.costmap.info.width)
        idx = gy * width + gx
        if idx < 0 or idx >= len(self.costmap.data):
            return True

        return int(self.costmap.data[idx]) >= self.path_occupied_threshold

    def update_obstacle_confirmation(
        self,
        has_obs: bool,
        center_map: Optional[Point2D],
    ) -> bool:
        if not has_obs or center_map is None:
            self.candidate_obstacle_center = None
            self.candidate_obstacle_count = 0
            return False

        if self.candidate_obstacle_center is None:
            self.candidate_obstacle_center = center_map
            self.candidate_obstacle_count = 1
        else:
            d = math.hypot(
                center_map[0] - self.candidate_obstacle_center[0],
                center_map[1] - self.candidate_obstacle_center[1],
            )
            if d <= self.dynamic_center_stable_dist:
                alpha = 0.35
                self.candidate_obstacle_center = (
                    (1.0 - alpha) * self.candidate_obstacle_center[0] + alpha * center_map[0],
                    (1.0 - alpha) * self.candidate_obstacle_center[1] + alpha * center_map[1],
                )
                self.candidate_obstacle_count += 1
            else:
                self.candidate_obstacle_center = center_map
                self.candidate_obstacle_count = 1

        return self.candidate_obstacle_count >= self.dynamic_confirm_frames

    def get_front_obstacle_info(self):
        """
        Return:
          has_obs, obs_min_x, center_map, front_map_points
        Detection area:
          x > dynamic_detect_x_min
          x <= dynamic_detect_x_max
          abs(y) <= dynamic_detect_y_abs
        """
        if not self.dynamic_layer.enabled or not self.dynamic_layer.is_fresh():
            return False, float('inf'), None, []

        n = min(
            len(self.dynamic_layer.local_points),
            len(self.dynamic_layer.map_points),
        )

        front_local = []
        front_map = []

        for i in range(n):
            lx, ly = self.dynamic_layer.local_points[i]
            mx, my = self.dynamic_layer.map_points[i]

            if lx <= self.dynamic_detect_x_min:
                continue
            if lx > self.dynamic_detect_x_max:
                continue
            if abs(ly) > self.dynamic_detect_y_abs:
                continue

            if self.is_static_map_occupied(mx, my):
                continue

            front_local.append((lx, ly))
            front_map.append((mx, my))

        cluster_indices = self.dynamic_layer.largest_cluster_indices(front_local)
        if cluster_indices:
            front_local = [front_local[i] for i in cluster_indices]
            front_map = [front_map[i] for i in cluster_indices]

        if len(front_local) < self.dynamic_min_obstacle_points:
            return False, float('inf'), None, []

        obs_min_x = min(x for x, _ in front_local)

        cx = sum(x for x, _ in front_map) / len(front_map)
        cy = sum(y for _, y in front_map) / len(front_map)
        center_map = (cx, cy)

        return True, obs_min_x, center_map, front_map

    def prune_dynamic_history(self) -> None:
        now = self.now_sec()

        self.dynamic_history = [
            (t, x, y)
            for (t, x, y) in self.dynamic_history
            if now - t <= self.dynamic_history_window_sec
        ]

    def update_dynamic_history(self, has_obs: bool, front_map_points: List[Point2D]) -> None:
        now = self.now_sec()

        if has_obs:
            for x, y in front_map_points:
                self.dynamic_history.append((now, float(x), float(y)))

        # 当前没看到障碍物时，不用空点覆盖历史，只按时间自然过期
        self.prune_dynamic_history()

    def dedup_dynamic_history_points(self) -> List[Point2D]:
        """
        历史窗口可能包含很多点。
        发布给 A* 前按分辨率去重，避免 PoseArray 太大。
        """
        if not self.dynamic_history:
            return []

        res = max(0.02, self.dynamic_history_publish_resolution)
        seen = set()
        result_reversed = []

        # 从最新点开始取，保证超过上限时保留较新的点
        for _, x, y in reversed(self.dynamic_history):
            key = (int(round(x / res)), int(round(y / res)))
            if key in seen:
                continue
            seen.add(key)
            result_reversed.append((x, y))

            if len(result_reversed) >= self.dynamic_history_max_publish_points:
                break

        result_reversed.reverse()
        return result_reversed

    def publish_dynamic_obstacle_overlay(self) -> None:
        msg = PoseArray()
        msg.header.frame_id = self.global_frame
        msg.header.stamp = self.get_clock().now().to_msg()

        for x, y in self.dedup_dynamic_history_points():
            p = Pose()
            p.position.x = float(x)
            p.position.y = float(y)
            p.position.z = 0.0
            p.orientation.w = 1.0
            msg.poses.append(p)

        self.dynamic_points_pub.publish(msg)

    def clear_dynamic_history(self, publish: bool = True) -> None:
        self.dynamic_history = []
        self.last_dynamic_replan_time = None
        self.last_dynamic_obstacle_center = None
        self.candidate_obstacle_center = None
        self.candidate_obstacle_count = 0

        if publish:
            self.publish_dynamic_obstacle_overlay()

    def dynamic_center_changed(self, center: Optional[Point2D]) -> bool:
        if center is None:
            return False

        if self.last_dynamic_obstacle_center is None:
            return True

        d = math.hypot(
            center[0] - self.last_dynamic_obstacle_center[0],
            center[1] - self.last_dynamic_obstacle_center[1],
        )
        return d >= self.dynamic_obstacle_update_dist

    def dynamic_replan_period_elapsed(self) -> bool:
        if self.last_dynamic_replan_time is None:
            return True

        return (
            self.now_sec() - self.last_dynamic_replan_time
            >= self.dynamic_astar_replan_period
        )

    def request_dynamic_replan(
        self,
        robot_pose: Pose2D,
        center: Optional[Point2D],
        force: bool = False,
    ) -> bool:
        if not self.dynamic_history:
            return False

        if not force:
            if not self.dynamic_replan_period_elapsed():
                return False
            if center is not None and not self.dynamic_center_changed(center):
                return False

        self.publish_dynamic_obstacle_overlay()

        ok = self.request_plan(robot_pose, kind='avoidance')
        if ok:
            self.last_dynamic_replan_time = self.now_sec()
            if center is not None:
                self.last_dynamic_obstacle_center = center

            self.get_logger().warn(
                f'Request dynamic A* replan. '
                f'history_points={len(self.dynamic_history)}, '
                f'published_points={len(self.dedup_dynamic_history_points())}'
            )

        return ok

    def should_exit_avoidance(self, robot_pose: Pose2D, current_has_obs: bool) -> bool:
        """
        退出避障条件：
          1. 当前雷达检测不到障碍物
          2. 历史障碍物点已经位于车体后方
        """
        if current_has_obs:
            return False

        # 历史点自然过期后，如果当前也无障碍物，则允许退出
        if not self.dynamic_history:
            return True

        rx, ry, yaw = robot_pose
        c = math.cos(yaw)
        s = math.sin(yaw)

        newest_points = [
            (ox, oy)
            for t, ox, oy in self.dynamic_history
            if self.now_sec() - t <= min(2.0, self.dynamic_history_window_sec)
        ]
        if not newest_points:
            newest_points = [(ox, oy) for _, ox, oy in self.dynamic_history]

        max_obs_x_body = max(
            c * (ox - rx) + s * (oy - ry)
            for ox, oy in newest_points
        )
        return max_obs_x_body < -self.dynamic_exit_clearance

    def exit_avoidance_and_replan_static(self, robot_pose: Pose2D) -> None:
        self.get_logger().info(
            'Exit dynamic avoidance: obstacle is behind robot and current scan is clear.'
        )

        self.avoidance_state = 'normal'
        self.clear_dynamic_history(publish=True)

        ok = self.request_plan(robot_pose, kind='normal')
        if not ok:
            self.publish_stop()

    # ───────────────────── Costmap callback ─────────────────────

    def costmap_cb(self, msg: OccupancyGrid) -> None:
        self.costmap = msg

    def static_map_cb(self, msg: OccupancyGrid) -> None:
        frame = msg.header.frame_id.strip('/')
        if frame and frame != self.global_frame:
            self.get_logger().warn(
                f'Static map frame is {frame}, expected {self.global_frame}. Ignore.',
                throttle_duration_sec=2.0,
            )
            return
        self.static_map = msg

    # ───────────────────── Main control loop ─────────────────────

    def is_dynamic_replan_pending(self) -> bool:
        return (
            self.waiting_for_plan
            and self.dynamic_keep_moving_during_replan
            and bool(self.global_path)
            and self.pending_plan_kind in ('avoidance', 'normal')
        )

    def control_loop(self) -> None:
        dynamic_replan_pending = self.is_dynamic_replan_pending()

        if self.waiting_for_plan and not dynamic_replan_pending:
            self.publish_stop()
            return

        if not self.global_path:
            return

        robot_pose = self.get_robot_pose()
        if robot_pose is None:
            self.publish_stop()
            return

        rx, ry, yaw = robot_pose

        # 1. Update current dynamic obstacle layer: body -> map
        self.dynamic_layer.update_map_points(robot_pose)

        # 2. Independent close-range safety stop.
        if self.dynamic_layer.should_emergency_stop():
            self.avoidance_state = 'wait'
            self.publish_stop()
            self.get_logger().warn(
                'Dynamic obstacle emergency stop.',
                throttle_duration_sec=1.0,
            )
            return

        # 3. Dynamic A* avoidance state machine
        if dynamic_replan_pending:
            if self.dynamic_history:
                self.publish_dynamic_obstacle_overlay()

        elif self.dynamic_avoidance_mode == 'off':
            if self.avoidance_state != 'normal':
                self.avoidance_state = 'normal'
                self.clear_dynamic_history(publish=True)

        elif self.dynamic_avoidance_mode == 'stop':
            pass

        elif self.dynamic_avoidance_mode == 'astar_replan':
            has_obs, obs_min_x, obs_center, front_map_points = self.get_front_obstacle_info()

            confirmed_has_obs = self.update_obstacle_confirmation(has_obs, obs_center)
            history_has_obs = confirmed_has_obs or (
                has_obs and self.avoidance_state in ('avoiding', 'wait')
            )

            self.update_dynamic_history(
                history_has_obs,
                front_map_points if history_has_obs else [],
            )

            # 只要处于避障相关状态，就持续发布历史 overlay。
            # 当前雷达看不到障碍物时，也不会用空点覆盖历史。
            if self.avoidance_state in ('avoiding', 'wait') or self.dynamic_history:
                self.publish_dynamic_obstacle_overlay()

            # 0.5 m 内停车
            if has_obs and obs_min_x <= self.dynamic_stop_distance:
                self.avoidance_state = 'wait'
                self.publish_stop()
                self.get_logger().warn(
                    f'Dynamic obstacle too close: {obs_min_x:.2f} m <= '
                    f'{self.dynamic_stop_distance:.2f} m. Stop.',
                    throttle_duration_sec=1.0,
                )
                return

            # 如果正在避障 / 等待，且满足退出条件，则清空动态 overlay，并用静态 costmap 重规划
            if self.avoidance_state in ('avoiding', 'wait'):
                if self.should_exit_avoidance(robot_pose, has_obs):
                    self.exit_avoidance_and_replan_static(robot_pose)
                    return

            # 0.5 m 以外、2.0 m 以内，进入动态 A* 避障
            if confirmed_has_obs and obs_min_x > self.dynamic_stop_distance:
                if self.avoidance_state != 'avoiding':
                    self.get_logger().warn(
                        f'Enter dynamic A* avoidance. obs_min_x={obs_min_x:.2f} m.'
                    )

                self.avoidance_state = 'avoiding'

                # 障碍物位置更新，或者第一次进入避障，触发动态 A*
                force = self.last_dynamic_replan_time is None
                replanned = self.request_dynamic_replan(
                    robot_pose,
                    obs_center,
                    force=force,
                )

                if replanned:
                    if not self.dynamic_keep_moving_during_replan:
                        self.publish_stop()
                        return
                    dynamic_replan_pending = True
                    self.get_logger().info(
                        'Dynamic A* replan pending: keep moving slowly on current path.',
                        throttle_duration_sec=1.0,
                    )

            # 等待状态：当前没看到障碍物，但还没满足退出条件，则尝试用历史障碍物重规划绕行
            elif self.avoidance_state == 'wait':
                if self.dynamic_history and self.dynamic_replan_period_elapsed():
                    self.avoidance_state = 'avoiding'
                    replanned = self.request_dynamic_replan(
                        robot_pose,
                        center=None,
                        force=True,
                    )
                    if replanned:
                        if not self.dynamic_keep_moving_during_replan:
                            self.publish_stop()
                            return
                        dynamic_replan_pending = True
                    else:
                        self.publish_stop()
                        return

                if not dynamic_replan_pending:
                    self.publish_stop()
                    return

            # avoiding 且当前看不到障碍物：
            # 不清空历史，继续跟踪已有的动态 A* 路径，直到满足退出条件
            elif self.avoidance_state == 'avoiding':
                pass

        else:
            self.get_logger().warn(
                f'Unknown dynamic_avoidance_mode={self.dynamic_avoidance_mode}. '
                f'Use normal path following.',
                throttle_duration_sec=2.0,
            )
            self.avoidance_state = 'normal'

        # 4. Prune passed waypoints
        self.prune_path(self.global_path, rx, ry)

        # 5. Check goal reached
        final_point = self.global_path[-1]
        if math.hypot(final_point.x - rx, final_point.y - ry) < self.goal_tolerance:
            self.global_path = []
            self.avoidance_state = 'normal'
            self.clear_dynamic_history(publish=True)
            self.publish_stop()
            self.get_logger().info('Goal reached.')
            return

        # 6. Select target from current global_path
        active_path = self.global_path
        target = self.choose_target_from_path(active_path, rx, ry)
        self.publish_path_points(active_path)

        if target is None:
            self.publish_stop()
            return

        # 7. Path tracking control
        if self.tracking_controller == 'pure_pursuit':
            vx, vy, wz = self.pure_pursuit_controller.compute(
                robot_pose,
                self.global_path,
                target,
                self.control_dt,
                obstacle_speed_scale=1.0,
            )
        else:
            vx, vy, wz = self.pid_controller.compute(
                robot_pose,
                self.global_path,
                target,
                self.control_dt,
            )

        # FW-mid 4T4D: vx + wz only
        vy = 0.0

        if dynamic_replan_pending:
            vx = min(vx, self.dynamic_replan_slow_vx_limit)
            wz = max(
                -self.dynamic_replan_slow_wz_limit,
                min(self.dynamic_replan_slow_wz_limit, wz),
            )

        self.publish_cmd(vx, vy, wz)

    # ───────────────────── Publishers ─────────────────────

    def publish_cmd(self, vx: float, vy: float, wz: float) -> None:
        msg = Twist()
        msg.linear.x = float(vx)
        msg.linear.y = float(vy)
        msg.angular.z = float(wz)
        self.cmd_pub.publish(msg)

    def reset_controllers(self) -> None:
        self.pid_controller.reset()
        self.pure_pursuit_controller.reset()

    def publish_stop(self) -> None:
        self.reset_controllers()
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
