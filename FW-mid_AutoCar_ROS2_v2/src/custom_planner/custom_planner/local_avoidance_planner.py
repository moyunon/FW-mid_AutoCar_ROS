#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Local detour planner for dynamic obstacle avoidance.

It does not replace the global A* planner.
It only generates a few temporary waypoints around an obstacle detected in
robot/body frame.

Designed for FW-mid 4T4D mode:
  output path is followed by PID using vx + wz only.
"""

import math
from typing import List, Optional, Tuple


Point2D = Tuple[float, float]
Pose2D = Tuple[float, float, float]


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


class LocalAvoidancePlanner:
    def __init__(self, node) -> None:
        self.node = node

        self.node.declare_parameter('local_replan_trigger_x_min', 0.10)
        self.node.declare_parameter('local_replan_trigger_x_max', 1.20)
        self.node.declare_parameter('local_replan_trigger_y_abs', 0.45)

        self.node.declare_parameter('local_replan_lateral_offset', 0.75)
        self.node.declare_parameter('local_replan_forward_margin', 0.70)
        self.node.declare_parameter('local_replan_rejoin_distance', 1.20)
        self.node.declare_parameter('local_replan_min_obstacle_points', 8)

        self.node.declare_parameter('local_replan_prefer_side', 'auto')  # auto / left / right
        self.node.declare_parameter('local_replan_hold_sec', 2.0)

        self.x_min = float(self.node.get_parameter('local_replan_trigger_x_min').value)
        self.x_max = float(self.node.get_parameter('local_replan_trigger_x_max').value)
        self.y_abs = float(self.node.get_parameter('local_replan_trigger_y_abs').value)

        self.lateral_offset = float(self.node.get_parameter('local_replan_lateral_offset').value)
        self.forward_margin = float(self.node.get_parameter('local_replan_forward_margin').value)
        self.rejoin_distance = float(self.node.get_parameter('local_replan_rejoin_distance').value)
        self.min_points = int(self.node.get_parameter('local_replan_min_obstacle_points').value)

        self.prefer_side = str(self.node.get_parameter('local_replan_prefer_side').value).lower()
        self.hold_sec = float(self.node.get_parameter('local_replan_hold_sec').value)

    def filter_front_obstacles(self, local_points: List[Point2D]) -> List[Point2D]:
        pts = []
        for x, y in local_points:
            if self.x_min <= x <= self.x_max and abs(y) <= self.y_abs:
                pts.append((x, y))
        return pts

    def has_front_obstacle(self, local_points: List[Point2D]) -> bool:
        return len(self.filter_front_obstacles(local_points)) >= self.min_points

    def choose_side(self, front_pts: List[Point2D], target_body_y: float = 0.0) -> int:
        """
        Return:
          +1: detour to +Y side
          -1: detour to -Y side
        """
        if self.prefer_side == 'left':
            return 1
        if self.prefer_side == 'right':
            return -1

        # Count obstacle points on both sides.
        pos_count = sum(1 for _, y in front_pts if y > 0.0)
        neg_count = sum(1 for _, y in front_pts if y < 0.0)

        # Prefer the side with fewer obstacle points.
        if pos_count < neg_count:
            return 1
        if neg_count < pos_count:
            return -1

        # Tie break: choose side closer to the original path/target direction.
        if target_body_y > 0.05:
            return 1
        if target_body_y < -0.05:
            return -1

        return 1

    def body_to_map(self, robot_pose: Pose2D, p_body: Point2D) -> Point2D:
        rx, ry, yaw = robot_pose
        bx, by = p_body
        c = math.cos(yaw)
        s = math.sin(yaw)

        mx = rx + c * bx - s * by
        my = ry + s * bx + c * by
        return mx, my

    def map_to_body(self, robot_pose: Pose2D, p_map: Point2D) -> Point2D:
        rx, ry, yaw = robot_pose
        mx, my = p_map
        dx = mx - rx
        dy = my - ry

        bx = math.cos(yaw) * dx + math.sin(yaw) * dy
        by = -math.sin(yaw) * dx + math.cos(yaw) * dy
        return bx, by

    def make_detour(
        self,
        robot_pose: Pose2D,
        local_points: List[Point2D],
        current_target: Optional[Point2D] = None,
    ) -> List[Point2D]:
        """
        Generate a 3-point temporary detour in map frame.

        The shape in body frame is roughly:
          go to side of obstacle -> pass obstacle -> return toward center/path
        """
        front_pts = self.filter_front_obstacles(local_points)
        if len(front_pts) < self.min_points:
            return []

        obs_x_min = min(x for x, _ in front_pts)
        obs_x_max = max(x for x, _ in front_pts)

        target_body_y = 0.0
        if current_target is not None:
            _, target_body_y = self.map_to_body(robot_pose, current_target)

        side = self.choose_side(front_pts, target_body_y)
        y_detour = side * self.lateral_offset

        x1 = max(0.20, obs_x_min - 0.15)
        x2 = obs_x_max + self.forward_margin
        x3 = obs_x_max + self.rejoin_distance

        body_waypoints = [
            (x1, y_detour),
            (x2, y_detour),
            (x3, 0.0),
        ]

        return [self.body_to_map(robot_pose, p) for p in body_waypoints]