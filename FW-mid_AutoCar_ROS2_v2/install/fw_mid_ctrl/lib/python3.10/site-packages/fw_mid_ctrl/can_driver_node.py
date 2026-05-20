#!/usr/bin/env python3
import rclpy
from rclpy.node import Node
from std_msgs.msg import String, Float32MultiArray
import json
import can
import struct
import math
import threading

class FwMidCanDriver(Node):
    def __init__(self):
        super().__init__('fw_mid_can_driver')
        
        # 声明参数：CAN接口名称
        self.declare_parameter('can_interface', 'can0')
        can_iface = self.get_parameter('can_interface').value
        
        # 订阅由 custom_planner 发出的 JSON 字典控制指令
        self.cmd_sub = self.create_subscription(String, '/fw_mid/command_dict', self.cmd_cb, 10)
        
        # 发布解析后的反馈信息 (可选：发布给其他ROS节点使用)
        self.fb_vel_pub = self.create_publisher(Float32MultiArray, '/fw_mid/feedback/velocity', 10)
        self.fb_bms_pub = self.create_publisher(Float32MultiArray, '/fw_mid/feedback/bms', 10)
        
        # Alive Rolling Counter (0-15循环)
        self.alive_counter = 0

        # 初始化 CAN 总线
        try:
            self.bus = can.interface.Bus(channel=can_iface, bustype='socketcan')
            self.get_logger().info(f"成功连接到CAN接口: {can_iface}")
            
            # 开启一个独立线程，专门用于持续接收和解析 CAN 总线数据
            self.receive_thread = threading.Thread(target=self.receive_can_messages, daemon=True)
            self.receive_thread.start()
            
        except Exception as e:
            self.get_logger().error(f"无法打开CAN接口 {can_iface}, 请确认系统是否已绑定硬件！错误: {e}")
            self.bus = None

    # ================= CAN 发送逻辑 =================
    def cmd_cb(self, msg):
        """ 解析 JSON 字典并打包成 CAN 帧发送 """
        if self.bus is None:
            return
            
        try:
            cmd = json.loads(msg.data)
            gear = int(cmd.get('gear', 6))       # 默认 6: 4T4D模式
            vx = float(cmd.get('vx', 0.0))       # m/s
            vy = float(cmd.get('vy', 0.0))       # m/s
            wz = float(cmd.get('wz', 0.0))       # °/s[cite: 2]
            
            self.send_can_ctrl_msg(gear, vx, vy, wz)
            
        except json.JSONDecodeError:
            self.get_logger().error("收到的指令不是有效的JSON字典格式！")

    def send_can_ctrl_msg(self, gear, vx, vy, wz):
        """ 将物理值转为 FW-mid 硬件报文 (Intel 格式) """
        vx_raw = int(vx / 0.001)  # 0.001m/s/bit[cite: 2]
        vy_raw = int(vy / 0.001)  # 0.001m/s/bit[cite: 2]
        wz_raw = int(wz / 0.01)   # 0.01°/s/bit[cite: 2]
        
        # 限制在 16-bit 有符号整数范围内
        vx_raw = max(-32768, min(32767, vx_raw))
        vy_raw = max(-32768, min(32767, vy_raw))
        wz_raw = max(-32768, min(32767, wz_raw))
        
        # 转换为无符号 16-bit 表示法
        vx_u16 = vx_raw & 0xFFFF
        vy_u16 = vy_raw & 0xFFFF
        wz_u16 = wz_raw & 0xFFFF
        
        payload = 0
        payload |= (gear & 0x0F) << 0         # Start bit: 0, Length: 4[cite: 2]
        payload |= (vx_u16 & 0xFFFF) << 4     # Start bit: 4, Length: 16[cite: 2]
        payload |= (wz_u16 & 0xFFFF) << 20    # Start bit: 20, Length: 16[cite: 2]
        payload |= (vy_u16 & 0xFFFF) << 36    # Start bit: 36, Length: 16[cite: 2]
        payload |= (self.alive_counter & 0x0F) << 52 # Start bit: 52, Length: 4[cite: 2]
        
        data = bytearray(struct.pack('<Q', payload))
        
        bcc = 0
        for i in range(7):
            bcc ^= data[i]
        data[7] = bcc # Check BCC[cite: 2]
        
        msg = can.Message(arbitration_id=0x18C4D1D0, data=data, is_extended_id=True)
        
        try:
            self.bus.send(msg)
        except can.CanError as e:
            self.get_logger().error(f"CAN发送失败: {e}")
            
        self.alive_counter = (self.alive_counter + 1) % 16

    # ================= CAN 接收与解析逻辑 =================
    def receive_can_messages(self):
        """ 在独立线程中持续监听 CAN 总线并解析反馈 """
        while rclpy.ok() and self.bus is not None:
            try:
                # 阻塞式接收，超时 0.1 秒
                msg = self.bus.recv(timeout=0.1)
                if msg is None:
                    continue
                
                # 验证 BCC 校验和 (通用逻辑：前7个字节的异或是否等于第8个字节)[cite: 2]
                if len(msg.data) == 8:
                    calc_bcc = 0
                    for i in range(7):
                        calc_bcc ^= msg.data[i]
                    if calc_bcc != msg.data[7]:
                        self.get_logger().warn(f"接收到ID为 {hex(msg.arbitration_id)} 的帧，但BCC校验失败！")
                        continue

                # 1. 解析运动控制状态反馈 (ctrl_fb)[cite: 2]
                if msg.arbitration_id == 0x18C4D1EF:
                    self.parse_ctrl_fb(msg.data)
                    
                # 2. 解析电池状态反馈 (bms_fb)[cite: 2]
                elif msg.arbitration_id == 0x18C4E1EF:
                    self.parse_bms_fb(msg.data)
                    
                # 3. 解析IO状态反馈 (io_fb)[cite: 2]
                elif msg.arbitration_id == 0x18C4DAEF:
                    self.parse_io_fb(msg.data)
                    
            except Exception as e:
                self.get_logger().error(f"CAN接收线程异常: {e}")

    def parse_ctrl_fb(self, data):
        """ 解析 0x18C4D1EF 运动控制反馈 """
        # 将 8 字节数据作为一个 64-bit 无符号整数解包 (小端模式)[cite: 2]
        payload = struct.unpack('<Q', data)[0]
        
        # 提取位域
        gear_raw = (payload >> 0) & 0x0F          # Length: 4[cite: 2]
        vx_raw   = (payload >> 4) & 0xFFFF        # Length: 16[cite: 2]
        wz_raw   = (payload >> 20) & 0xFFFF       # Length: 16[cite: 2]
        vy_raw   = (payload >> 36) & 0xFFFF       # Length: 16[cite: 2]
        
        # 将 16-bit 无符号整数转为有符号整数 (补码转换)
        if vx_raw & 0x8000: vx_raw -= 0x10000
        if vy_raw & 0x8000: vy_raw -= 0x10000
        if wz_raw & 0x8000: wz_raw -= 0x10000
            
        # 乘以精度恢复物理值
        vx = vx_raw * 0.001 # m/s[cite: 2]
        vy = vy_raw * 0.001 # m/s[cite: 2]
        wz = wz_raw * 0.01  # °/s[cite: 2]
        
        # 终端打印
        gear_dict = {0:"Disable", 1:"驻车", 2:"空档", 6:"4T4D", 8:"横移"}
        gear_str = gear_dict.get(gear_raw, "未知")
        self.get_logger().info(f"[运动反馈] 档位: {gear_str}, Vx: {vx:.3f} m/s, Vy: {vy:.3f} m/s, Wz: {wz:.2f} °/s")
        
        # 发布 ROS 话题
        msg = Float32MultiArray()
        msg.data = [float(gear_raw), vx, vy, wz]
        self.fb_vel_pub.publish(msg)

    def parse_bms_fb(self, data):
        """ 解析 0x18C4E1EF 电池状态反馈 """
        payload = struct.unpack('<Q', data)[0]
        
        vol_raw = (payload >> 0) & 0xFFFF         # Length: 16, Unsigned[cite: 2]
        cur_raw = (payload >> 16) & 0xFFFF        # Length: 16, Signed[cite: 2]
        cap_raw = (payload >> 32) & 0xFFFF        # Length: 16, Unsigned[cite: 2]
        
        # 电流是有符号的
        if cur_raw & 0x8000: cur_raw -= 0x10000
            
        voltage = vol_raw * 0.01  # V[cite: 2]
        current = cur_raw * 0.01  # A[cite: 2]
        capacity = cap_raw * 0.01 # Ah[cite: 2]
        
        self.get_logger().info(f"[电池反馈] 电压: {voltage:.2f} V, 电流: {current:.2f} A, 剩余容量: {capacity:.2f} Ah")
        
        msg = Float32MultiArray()
        msg.data = [voltage, current, capacity]
        self.fb_bms_pub.publish(msg)

    def parse_io_fb(self, data):
        """ 解析 0x18C4DAEF I/O 控制状态反馈 """
        payload = struct.unpack('<Q', data)[0]
        
        # 提取急停开关反馈 (Byte 5, Bit 40, Length 1)[cite: 2]
        estop_raw = (payload >> 40) & 0x01
        
        # 提取遥控器控制状态反馈 (Byte 5, Bit 41, Length 1)[cite: 2]
        rc_status_raw = (payload >> 41) & 0x01
        
        estop_str = "被按下 (停车)" if estop_raw == 1 else "已释放 (正常)"[cite: 2]
        rc_str = "遥控器控制" if rc_status_raw == 1 else "指令(CAN)控制"[cite: 2]
        
        self.get_logger().info(f"[IO反馈] 急停状态: {estop_str} | 控制权: {rc_str}")

def main(args=None):
    rclpy.init(args=args)
    node = FwMidCanDriver()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()