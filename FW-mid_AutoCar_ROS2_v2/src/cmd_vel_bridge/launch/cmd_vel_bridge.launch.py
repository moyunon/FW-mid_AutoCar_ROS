from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    vehicle_ip_arg = DeclareLaunchArgument(
        'vehicle_ip',
        default_value='192.168.93.55',
        description='Vehicle computer IP address',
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
            package='cmd_vel_bridge',
            executable='udp_sender_node',
            name='cmd_vel_udp_sender',
            output='screen',
            parameters=[{
                'target_ip': LaunchConfiguration('vehicle_ip'),
                'target_port': LaunchConfiguration('vehicle_port'),
                'max_vx': 0.5,
                'max_vy': 0.0,
                'max_wz_rad': 0.8,
                'drive_gear': 6,
                'zero_gear': 6,
            }],
        ),
    ])
