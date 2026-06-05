#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Dynamic obstacle layer for local navigation.

Input:
  PointCloud2 in robot/body frame, recommended:
    /fastlio2/body_cloud

Output:
  1. emergency stop decision
  2. trajectory collision cost for DWA / MPC / PID safety layer

The module is intentionally independent from a specific controller.
"""

import math
from typing import List, Tuple

from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2
from rclpy.qos import qos_profile_sensor_data


Point2D = Tuple[float, float]
Pose2D = Tuple[float, float, float]


class DynamicObstacleLayer:
    def __init__(self, node, robot_frame: str = "body") -> None:
        self.node = node
        self.robot_frame = robot_frame.strip("/")

        # 开关
        self.node.declare_parameter("enable_dynamic_obstacles", False)

        # 点云输入，建议使用 FAST-LIO 的 body_cloud，因为它通常已经在 body 坐标系下
        self.node.declare_parameter("dynamic_cloud_topic", "/fastlio2/body_cloud")

        # 点云有效时间，超过这个时间认为动态障碍物信息过期
        self.node.declare_parameter("dynamic_obstacle_timeout", 0.5)

        # 点云裁剪范围，单位 m，基于 robot_frame / body 坐标系
        self.node.declare_parameter("dynamic_x_min", -0.3)
        self.node.declare_parameter("dynamic_x_max", 2.0)
        self.node.declare_parameter("dynamic_y_abs", 1.0)
        self.node.declare_parameter("dynamic_z_min", -0.3)
        self.node.declare_parameter("dynamic_z_max", 1.0)

        # 点云降采样，避免 DWA 每个控制周期计算量太大
        self.node.declare_parameter("dynamic_point_step", 5)
        self.node.declare_parameter("dynamic_max_points", 120)

        # 轨迹碰撞半径和影响距离
        self.node.declare_parameter("dynamic_collision_radius", 0.42)
        self.node.declare_parameter("dynamic_influence_distance", 0.85)
        self.node.declare_parameter("dynamic_obstacle_weight", 4.0)

        # 前方紧急停车区域
        self.node.declare_parameter("dynamic_emergency_stop", True)
        self.node.declare_parameter("emergency_x_min", 0.0)
        self.node.declare_parameter("emergency_x_max", 0.45)
        self.node.declare_parameter("emergency_y_abs", 0.38)

        self.enabled = bool(self.node.get_parameter("enable_dynamic_obstacles").value)
        self.cloud_topic = str(self.node.get_parameter("dynamic_cloud_topic").value)
        self.timeout = float(self.node.get_parameter("dynamic_obstacle_timeout").value)

        self.x_min = float(self.node.get_parameter("dynamic_x_min").value)
        self.x_max = float(self.node.get_parameter("dynamic_x_max").value)
        self.y_abs = float(self.node.get_parameter("dynamic_y_abs").value)
        self.z_min = float(self.node.get_parameter("dynamic_z_min").value)
        self.z_max = float(self.node.get_parameter("dynamic_z_max").value)

        self.point_step = max(1, int(self.node.get_parameter("dynamic_point_step").value))
        self.max_points = max(10, int(self.node.get_parameter("dynamic_max_points").value))

        self.collision_radius = float(self.node.get_parameter("dynamic_collision_radius").value)
        self.influence_distance = float(self.node.get_parameter("dynamic_influence_distance").value)
        self.weight = float(self.node.get_parameter("dynamic_obstacle_weight").value)

        self.use_emergency_stop = bool(self.node.get_parameter("dynamic_emergency_stop").value)
        self.emergency_x_min = float(self.node.get_parameter("emergency_x_min").value)
        self.emergency_x_max = float(self.node.get_parameter("emergency_x_max").value)
        self.emergency_y_abs = float(self.node.get_parameter("emergency_y_abs").value)

        self.local_points: List[Point2D] = []
        self.map_points: List[Point2D] = []
        self.last_update_time = None

        if self.enabled:
            self.sub = self.node.create_subscription(
                PointCloud2,
                self.cloud_topic,
                self.cloud_cb,
                qos_profile_sensor_data,
            )
            self.node.get_logger().info(
                f"Dynamic obstacle layer enabled. cloud_topic={self.cloud_topic}, "
                f"robot_frame={self.robot_frame}"
            )
        else:
            self.sub = None
            self.node.get_logger().info("Dynamic obstacle layer disabled.")

    def cloud_cb(self, msg: PointCloud2) -> None:
        frame = msg.header.frame_id.strip("/")

        # 第一版要求点云最好在 robot_frame/body 下。
        # 如果不是，先直接警告并跳过，避免坐标系用错导致误刹车。
        if frame and frame != self.robot_frame:
            self.node.get_logger().warn(
                f"Dynamic cloud frame is '{frame}', expected '{self.robot_frame}'. "
                f"Skip this cloud. Use /fastlio2/body_cloud or transform cloud first.",
                throttle_duration_sec=2.0,
            )
            return

        pts: List[Point2D] = []
        i = 0

        for p in point_cloud2.read_points(
            msg,
            field_names=("x", "y", "z"),
            skip_nans=True,
        ):
            if i % self.point_step != 0:
                i += 1
                continue
            i += 1

            try:
                x = float(p[0])
                y = float(p[1])
                z = float(p[2])
            except Exception:
                x = float(p["x"])
                y = float(p["y"])
                z = float(p["z"])

            if x < self.x_min or x > self.x_max:
                continue
            if abs(y) > self.y_abs:
                continue
            if z < self.z_min or z > self.z_max:
                continue

            pts.append((x, y))

            if len(pts) >= self.max_points:
                break

        self.local_points = pts
        self.last_update_time = self.node.get_clock().now()

    def is_fresh(self) -> bool:
        if not self.enabled:
            return False
        if self.last_update_time is None:
            return False

        age = (self.node.get_clock().now() - self.last_update_time).nanoseconds * 1e-9
        return age <= self.timeout

    def update_map_points(self, robot_pose: Pose2D) -> None:
        """
        Convert current local obstacle points from robot frame to map frame.

        robot_pose:
          x, y, yaw in map frame
        """
        self.map_points = []

        if not self.enabled or not self.is_fresh():
            return

        rx, ry, yaw = robot_pose
        c = math.cos(yaw)
        s = math.sin(yaw)

        for lx, ly in self.local_points:
            mx = rx + c * lx - s * ly
            my = ry + s * lx + c * ly
            self.map_points.append((mx, my))

    def should_emergency_stop(self) -> bool:
        """
        Check a small rectangle in front of robot.
        This is independent from DWA and can be reused by PID / MPC later.
        """
        if not self.enabled or not self.use_emergency_stop or not self.is_fresh():
            return False

        for x, y in self.local_points:
            if self.emergency_x_min <= x <= self.emergency_x_max and abs(y) <= self.emergency_y_abs:
                return True

        return False

    def trajectory_cost(self, traj) -> float:
        """
        Dynamic obstacle cost for a candidate trajectory.

        traj:
          list of (x, y, yaw) in map frame

        Return:
          0.0 ~ 1.0 normal cost
          inf if collision
        """
        if not self.enabled or not self.is_fresh():
            return 0.0

        if not self.map_points:
            return 0.0

        min_dist = float("inf")

        for x, y, _ in traj:
            for ox, oy in self.map_points:
                d = math.hypot(x - ox, y - oy)
                if d < min_dist:
                    min_dist = d

                if d <= self.collision_radius:
                    return float("inf")

        if min_dist >= self.influence_distance:
            return 0.0

        denom = max(1e-3, self.influence_distance - self.collision_radius)
        return (self.influence_distance - min_dist) / denom