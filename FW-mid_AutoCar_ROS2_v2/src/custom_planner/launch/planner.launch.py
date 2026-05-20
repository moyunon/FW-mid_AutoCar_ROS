import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node

def generate_launch_description():
    pkg_dir = get_package_share_directory('custom_planner')
    map_yaml = os.path.join(pkg_dir, 'maps', 'underground', 'map_2d.yaml')

    return LaunchDescription([
        Node(package='custom_planner', executable='astar_node', 
             parameters=[{'map_yaml_path': map_yaml, 'cluster_radius_px': 18}]),
        Node(package='custom_planner', executable='local_navigator_node', output='screen'),
        Node(package='rviz2', executable='rviz2'),
        # Node(
        #     package='tf2_ros',
        #     executable='static_transform_publisher',
        #     arguments=['0', '0', '0', '0', '0', '0', 'map', 'odom'],
        #     output='screen'
        # ),
        # Node(
        #     package='tf2_ros',
        #     executable='static_transform_publisher',
        #     arguments=['0', '0', '0', '0', '0', '0', 'odom', 'base_link'],
        #     output='screen'
        # )
    ])