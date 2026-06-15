import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    pkg_dir = get_package_share_directory('global_planner')

    map_yaml = os.path.join(pkg_dir, 'maps', 'underground', 'map_2d.yaml')
    rviz_config = os.path.join(pkg_dir, 'rviz', 'default.rviz')

    return LaunchDescription([
        Node(
            package='global_planner',
            executable='astar_planner_node',
            name='astar_planner_node',
            output='screen',
            parameters=[{
                'map_yaml_path': map_yaml,
                'enable_forbidden_zones': False,
                'cluster_radius_px': 2,
                'min_cluster_area_px': 300,
                'max_cluster_area_px': 3000,
                'max_forbidden_width_m': 2.0,
                'max_forbidden_height_m': 2.0,
                'robot_length_m': 0.68,
                'robot_width_m': 0.55,
                'enable_dynamic_overlay': True,
                'dynamic_obstacle_topic': '/local_planner/dynamic_obstacle_points',
                'dynamic_inflation_radius': 0.5,
                'dynamic_overlay_timeout': 2.0,
            }],
        ),
        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            output='screen',
            arguments=['-d', rviz_config],
        ),
    ])
