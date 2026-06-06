#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Shared utility functions and type aliases for the autonomous vehicle stack.
"""

import math
from typing import Tuple, List

Point2D = Tuple[float, float]
Pose2D = Tuple[float, float, float]


def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp value to the range [lo, hi]."""
    return max(lo, min(hi, value))


def normalize_angle(angle: float) -> float:
    """Normalize an angle to the range [-pi, pi]."""
    while angle > math.pi:
        angle -= 2.0 * math.pi
    while angle < -math.pi:
        angle += 2.0 * math.pi
    return angle


def yaw_from_quaternion(q) -> float:
    """Extract yaw angle from a quaternion."""
    siny_cosp = 2.0 * (q.w * q.z + q.x * q.y)
    cosy_cosp = 1.0 - 2.0 * (q.y * q.y + q.z * q.z)
    return math.atan2(siny_cosp, cosy_cosp)


def body_to_map(robot_pose: Pose2D, point_body: Point2D) -> Point2D:
    """Transform a point from body frame to map frame."""
    rx, ry, yaw = robot_pose
    bx, by = point_body
    c = math.cos(yaw)
    s = math.sin(yaw)
    mx = rx + c * bx - s * by
    my = ry + s * bx + c * by
    return mx, my


def map_to_body(robot_pose: Pose2D, point_map: Point2D) -> Point2D:
    """Transform a point from map frame to body frame."""
    rx, ry, yaw = robot_pose
    mx, my = point_map
    dx = mx - rx
    dy = my - ry
    bx = math.cos(yaw) * dx + math.sin(yaw) * dy
    by = -math.sin(yaw) * dx + math.cos(yaw) * dy
    return bx, by
