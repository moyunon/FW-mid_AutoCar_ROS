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
