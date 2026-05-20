import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import socket

class Ros2SocketSender(Node):
    def __init__(self):
        super().__init__('ros2_socket_sender')
        
        # 1. 订阅本地规划器 custom_planner 输出的 JSON 字符串话题
        self.subscription = self.create_subscription(
            String,
            '/fw_mid/command_dict',
            self.listener_callback,
            10)
        
        # 2. 锁定车机的无线静态 IP 和自定义端口
        self.target_ip = "192.168.93.55"  
        self.target_port = 9999
        
        # 3. 建立高效率、低延迟的 UDP 套接字
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.get_logger().info(f"ROS 2 发送端就绪！控制指令无线传至 -> {self.target_ip}:{self.target_port}")

    def listener_callback(self, msg):
        try:
            # 4. 捕获本地的控制 JSON，直接打包甩过局域网
            data = msg.data.encode('utf-8')
            self.sock.sendto(data, (self.target_ip, self.target_port))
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
