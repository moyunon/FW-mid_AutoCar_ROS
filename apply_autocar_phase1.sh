#!/usr/bin/env bash
set -euo pipefail

# Run this script from the repository root: FW-mid_AutoCar_ROS

mkdir -p FW-mid_AutoCar_ROS2_v2/src/custom_planner/custom_planner
mkdir -p FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch

cat > FW-mid_AutoCar_ROS2_v2/src/custom_planner/custom_planner/cmd_vel_udp_sender.py <<'PY'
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
PY

cat > FW-mid_AutoCar_ROS2_v2/src/custom_planner/custom_planner/local_navigator_node.py <<'PY'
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
PY

cat > FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/scripts/socket_receiver_node.py <<'PY'
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""UDP JSON receiver on the vehicle computer.

Receives FW-mid command JSON from the ROS2 PC and republishes it inside ROS1 as:
  /fw_mid/command_dict std_msgs/String
"""

import json
import socket

import rospy
from std_msgs.msg import String


REQUIRED_NUMERIC_KEYS = ('vx', 'vy', 'wz')


def validate_and_normalize(raw: bytes) -> str:
    text = raw.decode('utf-8').strip()
    cmd = json.loads(text)

    gear = int(cmd.get('gear', 6))
    vx = float(cmd.get('vx', 0.0))
    vy = float(cmd.get('vy', 0.0))
    wz = float(cmd.get('wz', 0.0))  # degree/s for FW-mid CAN driver

    return json.dumps({'gear': gear, 'vx': vx, 'vy': vy, 'wz': wz}, separators=(',', ':'))


def ros1_socket_receiver() -> None:
    rospy.init_node('ros1_socket_receiver', anonymous=False)

    bind_ip = rospy.get_param('~bind_ip', '0.0.0.0')
    bind_port = int(rospy.get_param('~bind_port', 9999))
    allowed_sender_ip = rospy.get_param('~allowed_sender_ip', '')

    pub = rospy.Publisher('/fw_mid/command_dict', String, queue_size=10)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind_ip, bind_port))
    sock.settimeout(0.2)

    rospy.loginfo(
        'ROS1 UDP receiver ready: %s:%d, allowed_sender_ip=%s',
        bind_ip,
        bind_port,
        allowed_sender_ip or 'any',
    )

    while not rospy.is_shutdown():
        try:
            data, addr = sock.recvfrom(1024)
            sender_ip = addr[0]

            if allowed_sender_ip and sender_ip != allowed_sender_ip:
                rospy.logwarn_throttle(1.0, 'Ignore UDP packet from unexpected IP: %s', sender_ip)
                continue

            json_str = validate_and_normalize(data)
            pub.publish(String(data=json_str))
            rospy.logdebug('RX from %s: %s', sender_ip, json_str)

        except socket.timeout:
            continue
        except json.JSONDecodeError as exc:
            rospy.logwarn('Invalid JSON command: %s', exc)
        except UnicodeDecodeError as exc:
            rospy.logwarn('Invalid UTF-8 command: %s', exc)
        except Exception as exc:
            rospy.logerr('UDP receiver error: %s', exc)


if __name__ == '__main__':
    try:
        ros1_socket_receiver()
    except rospy.ROSInterruptException:
        pass
PY

cat > FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/scripts/can_driver_node.py <<'PY'
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import struct
import threading
from typing import Tuple

import can
import rospy
from std_msgs.msg import String, Float32MultiArray


class FwMidCanDriver:
    def __init__(self) -> None:
        can_iface = rospy.get_param('~can_interface', 'can0')

        self.max_vx = float(rospy.get_param('~max_vx', 0.6))          # m/s
        self.max_vy = float(rospy.get_param('~max_vy', 0.6))          # m/s
        self.max_wz = float(rospy.get_param('~max_wz', 60.0))         # degree/s
        self.cmd_timeout = float(rospy.get_param('~cmd_timeout', 0.5))
        self.send_rate = float(rospy.get_param('~send_rate', 20.0))
        self.drive_gear = int(rospy.get_param('~drive_gear', 6))
        self.stop_gear = int(rospy.get_param('~stop_gear', 1))

        self.cmd_sub = rospy.Subscriber('/fw_mid/command_dict', String, self.cmd_cb, queue_size=10)
        self.fb_vel_pub = rospy.Publisher('/fw_mid/feedback/velocity', Float32MultiArray, queue_size=10)
        self.fb_bms_pub = rospy.Publisher('/fw_mid/feedback/bms', Float32MultiArray, queue_size=10)

        self.alive_counter = 0
        self.last_cmd_time = rospy.Time(0)
        self.last_cmd: Tuple[int, float, float, float] = (self.stop_gear, 0.0, 0.0, 0.0)
        self.lock = threading.Lock()

        try:
            self.bus = can.interface.Bus(channel=can_iface, bustype='socketcan')
            rospy.loginfo('Connected to CAN interface: %s', can_iface)
        except Exception as exc:
            rospy.logerr('Cannot open CAN interface %s: %s', can_iface, exc)
            self.bus = None

        if self.bus is not None:
            self.receive_thread = threading.Thread(target=self.receive_can_messages, daemon=True)
            self.receive_thread.start()

        period = 1.0 / max(self.send_rate, 1.0)
        self.tx_timer = rospy.Timer(rospy.Duration(period), self.tx_timer_cb)
        rospy.loginfo('FW-mid CAN driver ready. send_rate=%.1f Hz, cmd_timeout=%.2f s', self.send_rate, self.cmd_timeout)

    @staticmethod
    def clamp(value: float, lo: float, hi: float) -> float:
        return max(lo, min(hi, value))

    def cmd_cb(self, msg: String) -> None:
        try:
            cmd = json.loads(msg.data)

            gear = int(cmd.get('gear', self.drive_gear))
            vx = self.clamp(float(cmd.get('vx', 0.0)), -self.max_vx, self.max_vx)
            vy = self.clamp(float(cmd.get('vy', 0.0)), -self.max_vy, self.max_vy)
            wz = self.clamp(float(cmd.get('wz', 0.0)), -self.max_wz, self.max_wz)  # degree/s

            with self.lock:
                self.last_cmd = (gear, vx, vy, wz)
                self.last_cmd_time = rospy.Time.now()

        except json.JSONDecodeError:
            rospy.logerr('Received command is not valid JSON: %s', msg.data)
        except (TypeError, ValueError) as exc:
            rospy.logerr('Invalid command field: %s, raw=%s', exc, msg.data)

    def tx_timer_cb(self, _event) -> None:
        if self.bus is None:
            return

        now = rospy.Time.now()
        with self.lock:
            age = (now - self.last_cmd_time).to_sec() if self.last_cmd_time != rospy.Time(0) else 1e9
            if age > self.cmd_timeout:
                gear, vx, vy, wz = self.stop_gear, 0.0, 0.0, 0.0
                rospy.logwarn_throttle(1.0, 'Command timeout %.2f s. Send stop command.', age)
            else:
                gear, vx, vy, wz = self.last_cmd

        self.send_can_ctrl_msg(gear, vx, vy, wz)

    def send_can_ctrl_msg(self, gear: int, vx: float, vy: float, wz: float) -> None:
        """Pack physical values into FW-mid CAN control frame."""
        vx_raw = int(vx / 0.001)    # 0.001 m/s/bit
        vy_raw = int(vy / 0.001)    # 0.001 m/s/bit
        wz_raw = int(wz / 0.01)     # 0.01 degree/s/bit

        vx_raw = max(-32768, min(32767, vx_raw))
        vy_raw = max(-32768, min(32767, vy_raw))
        wz_raw = max(-32768, min(32767, wz_raw))

        vx_u16 = vx_raw & 0xFFFF
        vy_u16 = vy_raw & 0xFFFF
        wz_u16 = wz_raw & 0xFFFF

        payload = 0
        payload |= (gear & 0x0F) << 0
        payload |= (vx_u16 & 0xFFFF) << 4
        payload |= (wz_u16 & 0xFFFF) << 20
        payload |= (vy_u16 & 0xFFFF) << 36
        payload |= (self.alive_counter & 0x0F) << 52

        data = bytearray(struct.pack('<Q', payload))
        bcc = 0
        for i in range(7):
            bcc ^= data[i]
        data[7] = bcc

        msg = can.Message(arbitration_id=0x18C4D1D0, data=data, is_extended_id=True)
        try:
            self.bus.send(msg)
            self.alive_counter = (self.alive_counter + 1) % 16
        except can.CanError as exc:
            rospy.logerr_throttle(1.0, 'CAN send failed: %s', exc)

    def receive_can_messages(self) -> None:
        while not rospy.is_shutdown() and self.bus is not None:
            try:
                msg = self.bus.recv(timeout=0.1)
                if msg is None:
                    continue

                if len(msg.data) == 8:
                    calc_bcc = 0
                    for i in range(7):
                        calc_bcc ^= msg.data[i]
                    if calc_bcc != msg.data[7]:
                        rospy.logwarn('Frame %s BCC check failed.', hex(msg.arbitration_id))
                        continue

                if msg.arbitration_id == 0x18C4D1EF:
                    self.parse_ctrl_fb(msg.data)
                elif msg.arbitration_id == 0x18C4E1EF:
                    self.parse_bms_fb(msg.data)
                elif msg.arbitration_id == 0x18C4DAEF:
                    self.parse_io_fb(msg.data)

            except Exception:
                # Avoid killing the receive thread because of transient CAN shutdown/errors.
                pass

    def parse_ctrl_fb(self, data: bytes) -> None:
        payload = struct.unpack('<Q', data)[0]
        gear_raw = (payload >> 0) & 0x0F
        vx_raw = (payload >> 4) & 0xFFFF
        wz_raw = (payload >> 20) & 0xFFFF
        vy_raw = (payload >> 36) & 0xFFFF

        if vx_raw & 0x8000:
            vx_raw -= 0x10000
        if vy_raw & 0x8000:
            vy_raw -= 0x10000
        if wz_raw & 0x8000:
            wz_raw -= 0x10000

        vx = vx_raw * 0.001
        vy = vy_raw * 0.001
        wz = wz_raw * 0.01

        gear_dict = {0: 'Disable', 1: '驻车', 2: '空档', 6: '4T4D', 8: '横移'}
        gear_str = gear_dict.get(gear_raw, '未知')
        rospy.loginfo_throttle(0.5, '[运动反馈] 档位: %s, Vx: %.3f m/s, Vy: %.3f m/s, Wz: %.2f deg/s', gear_str, vx, vy, wz)

        msg = Float32MultiArray()
        msg.data = [float(gear_raw), vx, vy, wz]
        self.fb_vel_pub.publish(msg)

    def parse_bms_fb(self, data: bytes) -> None:
        payload = struct.unpack('<Q', data)[0]
        vol_raw = (payload >> 0) & 0xFFFF
        cur_raw = (payload >> 16) & 0xFFFF
        cap_raw = (payload >> 32) & 0xFFFF

        if cur_raw & 0x8000:
            cur_raw -= 0x10000

        voltage = vol_raw * 0.01
        current = cur_raw * 0.01
        capacity = cap_raw * 0.01

        rospy.loginfo_throttle(2.0, '[电池反馈] 电压: %.2f V, 电流: %.2f A, 剩余容量: %.2f Ah', voltage, current, capacity)

        msg = Float32MultiArray()
        msg.data = [voltage, current, capacity]
        self.fb_bms_pub.publish(msg)

    def parse_io_fb(self, data: bytes) -> None:
        payload = struct.unpack('<Q', data)[0]
        estop_raw = (payload >> 40) & 0x01
        rc_status_raw = (payload >> 41) & 0x01

        estop_str = '被按下 (停车)' if estop_raw == 1 else '已释放 (正常)'
        rc_str = '遥控器控制' if rc_status_raw == 1 else '指令(CAN)控制'
        rospy.loginfo_throttle(2.0, '[IO反馈] 急停状态: %s | 控制权: %s', estop_str, rc_str)


if __name__ == '__main__':
    try:
        rospy.init_node('fw_mid_can_driver')
        node = FwMidCanDriver()
        rospy.spin()
    except rospy.ROSInterruptException:
        pass
PY

cat > FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch/driver.launch <<'XML'
<launch>
  <arg name="can_interface" default="can0" />
  <arg name="bind_ip" default="0.0.0.0" />
  <arg name="bind_port" default="9999" />
  <arg name="allowed_sender_ip" default="" />

  <node pkg="fw_mid_ctrl"
        type="socket_receiver_node.py"
        name="ros1_socket_receiver"
        output="screen">
    <param name="bind_ip" value="$(arg bind_ip)" />
    <param name="bind_port" value="$(arg bind_port)" />
    <param name="allowed_sender_ip" value="$(arg allowed_sender_ip)" />
  </node>

  <node pkg="fw_mid_ctrl"
        type="can_driver_node.py"
        name="fw_mid_can_driver"
        output="screen">
    <param name="can_interface" value="$(arg can_interface)" />
    <param name="cmd_timeout" value="0.5" />
    <param name="send_rate" value="20.0" />
    <param name="max_vx" value="0.6" />
    <param name="max_vy" value="0.6" />
    <param name="max_wz" value="60.0" />
    <param name="stop_gear" value="1" />
  </node>
</launch>
XML

cat > FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/CMakeLists.txt <<'CMAKE'
cmake_minimum_required(VERSION 3.0.2)
project(fw_mid_ctrl)

find_package(catkin REQUIRED COMPONENTS
  rospy
  std_msgs
)

catkin_package()

catkin_install_python(PROGRAMS
  scripts/can_driver_node.py
  scripts/socket_receiver_node.py
  DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION}
)

install(DIRECTORY launch
  DESTINATION ${CATKIN_PACKAGE_SHARE_DESTINATION}
)
CMAKE

python3 - <<'PY'
from pathlib import Path

setup = Path('FW-mid_AutoCar_ROS2_v2/src/custom_planner/setup.py')
text = setup.read_text()
if "cmd_vel_udp_sender" not in text:
    text = text.replace(
        "'local_navigator_node = custom_planner.local_navigator_node:main'",
        "'local_navigator_node = custom_planner.local_navigator_node:main',\n  'cmd_vel_udp_sender = custom_planner.cmd_vel_udp_sender:main'",
    )
setup.write_text(text)

pkg = Path('FW-mid_AutoCar_ROS2_v2/src/custom_planner/package.xml')
text = pkg.read_text()
for dep in ['tf2_ros']:
    if f'<depend>{dep}</depend>' not in text:
        text = text.replace(' <depend>std_msgs</depend>', f' <depend>std_msgs</depend>\n\n <depend>{dep}</depend>')
pkg.write_text(text)
PY

cat > FW-mid_AutoCar_ROS2_v2/src/custom_planner/launch/planner.launch.py <<'PY'
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    pkg_dir = get_package_share_directory('custom_planner')
    map_yaml = os.path.join(pkg_dir, 'maps', 'underground', 'map_2d.yaml')

    vehicle_ip_arg = DeclareLaunchArgument(
        'vehicle_ip',
        default_value='192.168.93.55',
        description='Vehicle computer IP address in the LAN',
    )
    vehicle_port_arg = DeclareLaunchArgument(
        'vehicle_port',
        default_value='9999',
        description='Vehicle UDP receiver port',
    )

    return LaunchDescription([
        vehicle_ip_arg,
        vehicle_port_arg,

        Node(
            package='custom_planner',
            executable='astar_node',
            name='astar_planner_node',
            output='screen',
            parameters=[{
                'map_yaml_path': map_yaml,
                'cluster_radius_px': 18,
            }],
        ),

        Node(
            package='custom_planner',
            executable='local_navigator_node',
            name='local_navigator_node',
            output='screen',
            parameters=[{
                'global_frame': 'map',
                'robot_frame': 'base_link',
                'max_vx': 0.25,
                'max_vy': 0.25,
                'max_wz': 0.6,
                'lookahead_distance': 0.5,
                'goal_tolerance': 0.20,
            }],
        ),

        Node(
            package='custom_planner',
            executable='cmd_vel_udp_sender',
            name='cmd_vel_udp_sender',
            output='screen',
            parameters=[{
                'target_ip': LaunchConfiguration('vehicle_ip'),
                'target_port': LaunchConfiguration('vehicle_port'),
                'max_vx': 0.5,
                'max_vy': 0.5,
                'max_wz_rad': 0.8,
                'drive_gear': 6,
                'zero_gear': 6,
            }],
        ),

        Node(package='rviz2', executable='rviz2', output='screen'),
    ])
PY

echo "Phase-1 code changes applied. Rebuild ROS1 and ROS2 workspaces before running."
