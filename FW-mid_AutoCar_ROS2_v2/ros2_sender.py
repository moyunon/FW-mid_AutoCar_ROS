import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import socket

class Ros2SocketSender(Node):
    def __init__(self):
        super().__init__('ros2_socket_sender')
        
        # 1. 订阅本地规划器 custom_planner 输出的控制话题
        self.subscription = self.create_subscription(
            String,
            '/fw_mid/command_dict',
            self.listener_callback,
            10)
        
        # 一劳永逸改动：使用全网通用广播地址，再也不用管车机换热点后的 IP 了！
        self.target_ip = "255.255.255.255"  
        self.target_port = 9999
        
        # 3. 建立 UDP 套接字并开启操作系统的广播（Broadcast）权限
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        
        self.get_logger().info(f"🛰️ ROS 2 无线广播发射端就绪！全网搜寻车机端口 -> {self.target_port}")

    def listener_callback(self, msg):
        try:
            # 4. 捕获本地的话题字符串，打包甩过局域网
            raw_str = msg.data
            data = raw_str.encode('utf-8')
            self.sock.sendto(data, (self.target_ip, self.target_port))
            
            # 核心新增要求：每一次发送，都毫无保留地在当前终端打印出发送的值！
            self.get_logger().info(f" [已发送控制数据] -> {raw_str}")
            
        except Exception as e:
            self.get_logger().error(f"无线发送失败: {e}")

def main(args=None):
    rclpy.init(args=args)
    node = Ros2SocketSender()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()