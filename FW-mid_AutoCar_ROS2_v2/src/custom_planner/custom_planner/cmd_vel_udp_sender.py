#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ROS2 /cmd_vel -> UDP JSON bridge for FW-mid chassis.

ROS2 side uses the standard geometry_msgs/Twist topic:
  /cmd_vel.linear.x   -> vx [m/s]
  /cmd_vel.linear.y   -> vy [m/s]
  /cmd_vel.angular.z  -> wz [rad/s]

FW-mid JSON side uses:
  {"gear": 6, "vx": m/s, "vy": m/s, "wz": deg/s}
"""

import json
import math
import socket
from typing import Optional

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


class CmdVelUdpSender(Node):
    def __init__(self) -> None:
        super().__init__('cmd_vel_udp_sender')

        self.declare_parameter('target_ip', '192.168.93.55')
        self.declare_parameter('target_port', 9999)
        self.declare_parameter('source_ip', '')
        self.declare_parameter('cmd_vel_topic', '/cmd_vel')

        self.declare_parameter('drive_gear', 6)
        self.declare_parameter('zero_gear', 6)
        self.declare_parameter('max_vx', 0.5)          # m/s
        self.declare_parameter('max_vy', 0.5)          # m/s
        self.declare_parameter('max_wz_rad', 0.8)      # rad/s
        self.declare_parameter('deadband_v', 1e-3)
        self.declare_parameter('deadband_w', 1e-3)

        self.target_ip = str(self.get_parameter('target_ip').value)
        self.target_port = int(self.get_parameter('target_port').value)
        self.source_ip = str(self.get_parameter('source_ip').value)
        self.drive_gear = int(self.get_parameter('drive_gear').value)
        self.zero_gear = int(self.get_parameter('zero_gear').value)
        self.max_vx = float(self.get_parameter('max_vx').value)
        self.max_vy = float(self.get_parameter('max_vy').value)
        self.max_wz_rad = float(self.get_parameter('max_wz_rad').value)
        self.deadband_v = float(self.get_parameter('deadband_v').value)
        self.deadband_w = float(self.get_parameter('deadband_w').value)
        cmd_vel_topic = str(self.get_parameter('cmd_vel_topic').value)

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if self.source_ip:
            # Optional: bind to a specific PC interface when WiFi and Ethernet exist together.
            self.sock.bind((self.source_ip, 0))

        self.sub = self.create_subscription(Twist, cmd_vel_topic, self.cmd_cb, 10)

        self.get_logger().info(
            f'/cmd_vel UDP bridge ready: {cmd_vel_topic} -> '
            f'{self.target_ip}:{self.target_port}, source_ip={self.source_ip or "auto"}'
        )

    def cmd_cb(self, msg: Twist) -> None:
        vx = clamp(float(msg.linear.x), -self.max_vx, self.max_vx)
        vy = clamp(float(msg.linear.y), -self.max_vy, self.max_vy)
        wz_rad = clamp(float(msg.angular.z), -self.max_wz_rad, self.max_wz_rad)

        if abs(vx) < self.deadband_v:
            vx = 0.0
        if abs(vy) < self.deadband_v:
            vy = 0.0
        if abs(wz_rad) < self.deadband_w:
            wz_rad = 0.0

        gear = self.zero_gear if (vx == 0.0 and vy == 0.0 and wz_rad == 0.0) else self.drive_gear

        # FW-mid CAN driver expects angular velocity in degree/s.
        cmd = {
            'gear': gear,
            'vx': round(vx, 3),
            'vy': round(vy, 3),
            'wz': round(math.degrees(wz_rad), 3),
        }

        try:
            data = json.dumps(cmd, separators=(',', ':')).encode('utf-8')
            self.sock.sendto(data, (self.target_ip, self.target_port))
        except OSError as exc:
            self.get_logger().error(f'UDP send failed: {exc}')


def main(args: Optional[list] = None) -> None:
    rclpy.init(args=args)
    node = CmdVelUdpSender()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
