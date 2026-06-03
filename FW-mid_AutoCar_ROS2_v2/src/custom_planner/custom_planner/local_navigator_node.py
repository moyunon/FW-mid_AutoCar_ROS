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
from nav_msgs.msg import Path
from nav_msgs.srv import GetPlan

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

        self.global_frame = str(self.get_parameter('global_frame').value)
        self.robot_frame = str(self.get_parameter('robot_frame').value)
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

        self.cmd_pub = self.create_publisher(Twist, cmd_vel_topic, 10)
        self.plan_pub = self.create_publisher(Path, plan_topic, 1)
        self.goal_sub = self.create_subscription(PoseStamped, '/goal_pose', self.goal_cb, 1)
        self.plan_client = self.create_client(GetPlan, planner_service)

        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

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
        self.prune_passed_waypoints(rx, ry)

        final_x, final_y = self.global_path[-1]
        if math.hypot(final_x - rx, final_y - ry) < self.goal_tolerance:
            self.global_path = []
            self.publish_stop()
            self.get_logger().info('Goal reached. Stop.')
            return

        target = self.choose_target(rx, ry)
        if target is None:
            self.publish_stop()
            return

        tx, ty = target
        dx = tx - rx
        dy = ty - ry

        # Convert map-frame position error to base_link/body frame.
        x_body = math.cos(yaw) * dx + math.sin(yaw) * dy
        y_body = -math.sin(yaw) * dx + math.cos(yaw) * dy

        vx = clamp(self.k_xy * x_body, -self.max_vx, self.max_vx)
        vy = clamp(self.k_xy * y_body, -self.max_vy, self.max_vy)

        wz = 0.0
        if self.face_path:
            target_yaw = math.atan2(dy, dx)
            yaw_error = normalize_angle(target_yaw - yaw)
            wz = clamp(self.k_yaw * yaw_error, -self.max_wz, self.max_wz)

        self.publish_cmd(vx, vy, wz)

    def publish_cmd(self, vx: float, vy: float, wz: float) -> None:
        msg = Twist()
        msg.linear.x = float(vx)
        msg.linear.y = float(vy)
        msg.angular.z = float(wz)
        self.cmd_pub.publish(msg)

    def publish_stop(self) -> None:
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
