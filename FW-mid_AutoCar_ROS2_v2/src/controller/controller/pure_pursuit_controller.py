#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import math
from typing import Sequence

from common_utils import clamp, normalize_angle, Pose2D


class PurePursuitController:
    """
    Pure pursuit controller for FW-mid 4T4D mode.

    Output:
      vx: forward velocity, m/s
      vy: always 0.0
      wz: yaw rate, rad/s
    """

    def __init__(self, node) -> None:
        self.node = node

        self.node.declare_parameter("pp_k_v", 0.55)
        self.node.declare_parameter("pp_min_vx", 0.04)
        self.node.declare_parameter("pp_max_vx", 0.26)
        self.node.declare_parameter("pp_max_wz", 0.22)

        self.node.declare_parameter("pp_heading_gain", 0.30)
        self.node.declare_parameter("pp_curvature_slowdown", 0.75)
        self.node.declare_parameter("pp_approach_dist", 0.80)
        self.node.declare_parameter("pp_stop_rotate_yaw", 1.85)

        self.node.declare_parameter("pp_accel_limit_v", 0.25)
        self.node.declare_parameter("pp_accel_limit_wz", 0.30)
        self.node.declare_parameter("pp_deadband_v", 0.015)
        self.node.declare_parameter("pp_deadband_wz", 0.025)

        self.k_v = float(self.node.get_parameter("pp_k_v").value)
        self.min_vx = float(self.node.get_parameter("pp_min_vx").value)
        self.max_vx = float(self.node.get_parameter("pp_max_vx").value)
        self.max_wz = float(self.node.get_parameter("pp_max_wz").value)

        self.heading_gain = float(self.node.get_parameter("pp_heading_gain").value)
        self.curvature_slowdown = float(
            self.node.get_parameter("pp_curvature_slowdown").value
        )
        self.approach_dist = float(self.node.get_parameter("pp_approach_dist").value)
        self.stop_rotate_yaw = float(self.node.get_parameter("pp_stop_rotate_yaw").value)

        self.accel_limit_v = float(self.node.get_parameter("pp_accel_limit_v").value)
        self.accel_limit_wz = float(self.node.get_parameter("pp_accel_limit_wz").value)
        self.deadband_v = float(self.node.get_parameter("pp_deadband_v").value)
        self.deadband_wz = float(self.node.get_parameter("pp_deadband_wz").value)

        self.prev_cmd = (0.0, 0.0)

    def reset(self) -> None:
        self.prev_cmd = (0.0, 0.0)

    def limit_rate(self, target: float, previous: float, limit: float, dt: float) -> float:
        delta = limit * max(dt, 1e-3)
        return clamp(target, previous - delta, previous + delta)

    def compute(
        self,
        robot_pose: Pose2D,
        path: Sequence,
        target,
        dt: float,
        obstacle_speed_scale: float = 1.0,
    ):
        if not path or target is None:
            self.reset()
            return 0.0, 0.0, 0.0

        rx, ry, yaw = robot_pose

        dx = target.x - rx
        dy = target.y - ry

        x_body = math.cos(yaw) * dx + math.sin(yaw) * dy
        y_body = -math.sin(yaw) * dx + math.cos(yaw) * dy

        ld2 = max(x_body * x_body + y_body * y_body, 1e-4)
        ld = math.sqrt(ld2)
        curvature = 2.0 * y_body / ld2

        goal = path[-1]
        goal_dist = math.hypot(goal.x - rx, goal.y - ry)

        vx = self.k_v * max(0.0, x_body)
        vx = clamp(vx, 0.0, self.max_vx)

        if goal_dist < self.approach_dist:
            vx *= clamp(goal_dist / self.approach_dist, 0.15, 1.0)

        curvature_scale = 1.0 / (
            1.0 + self.curvature_slowdown * abs(curvature)
        )
        vx *= clamp(curvature_scale, 0.20, 1.0)
        vx *= clamp(obstacle_speed_scale, 0.0, 1.0)

        heading_error = normalize_angle(target.yaw - yaw)
        point_heading_error = math.atan2(y_body, max(0.05, x_body))

        if abs(point_heading_error) > self.stop_rotate_yaw:
            vx = 0.0

        if 0.0 < vx < self.min_vx and goal_dist > 0.25:
            vx = self.min_vx

        wz = vx * curvature + self.heading_gain * heading_error
        wz = clamp(wz, -self.max_wz, self.max_wz)

        prev_vx, prev_wz = self.prev_cmd
        vx = self.limit_rate(vx, prev_vx, self.accel_limit_v, dt)
        wz = self.limit_rate(wz, prev_wz, self.accel_limit_wz, dt)

        if abs(vx) < self.deadband_v:
            vx = 0.0
        if abs(wz) < self.deadband_wz:
            wz = 0.0

        self.prev_cmd = (vx, wz)
        return vx, 0.0, wz
