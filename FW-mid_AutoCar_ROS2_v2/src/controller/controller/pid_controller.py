#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import math
from typing import Sequence

from common_utils import clamp, normalize_angle, Pose2D


class PIDPathController:
    """
    PID path follower for FW-mid 4T4D mode.

    Output:
      vx: forward velocity, m/s
      vy: always 0.0
      wz: yaw rate, rad/s

    This matches FW-mid gear 6 / 4T4D:
      vx + wz are valid.
      vy is not used.
    """

    def __init__(self, node) -> None:
        self.node = node

        self.node.declare_parameter("pid_kp_yaw", 1.10)
        self.node.declare_parameter("pid_ki_yaw", 0.00)
        self.node.declare_parameter("pid_kd_yaw", 0.25)
        self.node.declare_parameter("pid_kp_lateral", 0.80)

        self.node.declare_parameter("pid_k_v", 0.55)
        self.node.declare_parameter("pid_ki_v", 0.00)
        self.node.declare_parameter("pid_kd_v", 0.00)
        self.node.declare_parameter("pid_min_vx", 0.04)
        self.node.declare_parameter("pid_max_vx", 0.28)
        self.node.declare_parameter("pid_max_wz", 0.22)

        self.node.declare_parameter("pid_yaw_deadband", 0.035)
        self.node.declare_parameter("pid_integral_limit", 0.4)

        self.node.declare_parameter("pid_slowdown_yaw", 0.75)
        self.node.declare_parameter("pid_stop_rotate_yaw", 1.35)
        self.node.declare_parameter("pid_approach_dist", 0.80)

        self.node.declare_parameter("pid_accel_limit_v", 0.35)
        self.node.declare_parameter("pid_accel_limit_wz", 0.40)

        self.node.declare_parameter("pid_deadband_v", 0.015)
        self.node.declare_parameter("pid_deadband_wz", 0.025)

        self.kp_yaw = float(self.node.get_parameter("pid_kp_yaw").value)
        self.ki_yaw = float(self.node.get_parameter("pid_ki_yaw").value)
        self.kd_yaw = float(self.node.get_parameter("pid_kd_yaw").value)
        self.kp_lateral = float(self.node.get_parameter("pid_kp_lateral").value)

        self.k_v = float(self.node.get_parameter("pid_k_v").value)
        self.ki_v = float(self.node.get_parameter("pid_ki_v").value)
        self.kd_v = float(self.node.get_parameter("pid_kd_v").value)
        self.min_vx = float(self.node.get_parameter("pid_min_vx").value)
        self.max_vx = float(self.node.get_parameter("pid_max_vx").value)
        self.max_wz = float(self.node.get_parameter("pid_max_wz").value)

        self.yaw_deadband = float(self.node.get_parameter("pid_yaw_deadband").value)
        self.integral_limit = float(self.node.get_parameter("pid_integral_limit").value)

        self.slowdown_yaw = float(self.node.get_parameter("pid_slowdown_yaw").value)
        self.stop_rotate_yaw = float(self.node.get_parameter("pid_stop_rotate_yaw").value)
        self.approach_dist = float(self.node.get_parameter("pid_approach_dist").value)

        self.accel_limit_v = float(self.node.get_parameter("pid_accel_limit_v").value)
        self.accel_limit_wz = float(self.node.get_parameter("pid_accel_limit_wz").value)

        self.deadband_v = float(self.node.get_parameter("pid_deadband_v").value)
        self.deadband_wz = float(self.node.get_parameter("pid_deadband_wz").value)

        self.x_integral = 0.0
        self.prev_x_error = 0.0
        self.yaw_integral = 0.0
        self.prev_yaw_error = 0.0
        self.prev_cmd = (0.0, 0.0)

    def reset(self) -> None:
        self.x_integral = 0.0
        self.prev_x_error = 0.0
        self.yaw_integral = 0.0
        self.prev_yaw_error = 0.0
        self.prev_cmd = (0.0, 0.0)

    def limit_rate(self, target: float, previous: float, limit: float, dt: float) -> float:
        delta = limit * max(dt, 1e-3)
        return clamp(target, previous - delta, previous + delta)

    @staticmethod
    def point_xy(point):
        if hasattr(point, "x") and hasattr(point, "y"):
            return float(point.x), float(point.y)
        return float(point[0]), float(point[1])

    @staticmethod
    def point_yaw(point) -> float:
        return float(getattr(point, "yaw", 0.0))

    def compute(
        self,
        robot_pose: Pose2D,
        global_path: Sequence,
        target,
        dt: float,
    ):
        if not global_path:
            self.reset()
            return 0.0, 0.0, 0.0

        rx, ry, yaw = robot_pose
        tx, ty = self.point_xy(target)
        target_yaw = self.point_yaw(target)
        goal_x, goal_y = self.point_xy(global_path[-1])

        dx = tx - rx
        dy = ty - ry

        # Map-frame target error -> body-frame target error.
        x_body = math.cos(yaw) * dx + math.sin(yaw) * dy
        y_body = -math.sin(yaw) * dx + math.cos(yaw) * dy

        # For 4T4D mode, only vx + wz are used.
        # x_body is tracked by vx. y_body and path yaw are corrected by wz.
        x_error = max(0.0, x_body)
        lateral_error = math.atan2(y_body, max(0.05, x_body))
        heading_error = normalize_angle(target_yaw - yaw)
        yaw_error = heading_error + self.kp_lateral * lateral_error
        yaw_error = normalize_angle(yaw_error)

        if abs(yaw_error) < self.yaw_deadband:
            yaw_error = 0.0

        self.x_integral += x_error * dt
        self.x_integral = clamp(
            self.x_integral,
            -self.integral_limit,
            self.integral_limit,
        )
        x_derivative = (x_error - self.prev_x_error) / max(dt, 1e-3)

        self.yaw_integral += yaw_error * dt
        self.yaw_integral = clamp(
            self.yaw_integral,
            -self.integral_limit,
            self.integral_limit,
        )

        yaw_derivative = (yaw_error - self.prev_yaw_error) / max(dt, 1e-3)

        wz = (
            self.kp_yaw * yaw_error +
            self.ki_yaw * self.yaw_integral +
            self.kd_yaw * yaw_derivative
        )
        wz = clamp(wz, -self.max_wz, self.max_wz)

        goal_dist = math.hypot(goal_x - rx, goal_y - ry)

        vx = (
            self.k_v * x_error +
            self.ki_v * self.x_integral +
            self.kd_v * x_derivative
        )
        vx = clamp(vx, 0.0, self.max_vx)

        # Slow down near final goal.
        if goal_dist < self.approach_dist:
            vx *= clamp(goal_dist / self.approach_dist, 0.15, 1.0)

        # Slow down when heading error is large.
        if abs(yaw_error) > self.stop_rotate_yaw:
            vx = 0.0
        else:
            yaw_scale = 1.0 - abs(yaw_error) / max(self.slowdown_yaw, 1e-3)
            yaw_scale = clamp(yaw_scale, 0.20, 1.0)
            vx *= yaw_scale

        # Avoid tiny creeping commands.
        if 0.0 < vx < self.min_vx and goal_dist > 0.25:
            vx = self.min_vx

        prev_vx, prev_wz = self.prev_cmd
        vx = self.limit_rate(vx, prev_vx, self.accel_limit_v, dt)
        wz = self.limit_rate(wz, prev_wz, self.accel_limit_wz, dt)

        if abs(vx) < self.deadband_v:
            vx = 0.0
        if abs(wz) < self.deadband_wz:
            wz = 0.0

        self.prev_x_error = x_error
        self.prev_yaw_error = yaw_error
        self.prev_cmd = (vx, wz)

        return vx, 0.0, wz
