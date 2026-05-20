import os
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

def generate_launch_description():
    # 默认指向你放进 maps 文件夹的 pcd 文件
    default_pcd_path = PathJoinSubstitution([
        FindPackageShare('hba'), 'maps', 'underground', 'map.pcd'
    ])

    pcd_file_arg = DeclareLaunchArgument(
        'pcd_file',
        default_value=default_pcd_path,
        description='Path to the optimized PCD file'
    )

    octomap_config_path = PathJoinSubstitution(
        [FindPackageShare("pcd2grid"), "config", "octomap_params.yaml"]
    )

    pcd_publisher_node = Node(
        package='pcl_ros',
        executable='pcd_to_pointcloud',
        name='pcd_to_pointcloud',
        parameters=[{
            'file_name': LaunchConfiguration('pcd_file'),
            'tf_frame': 'map',
            'interval': 1.0  # 每秒发布一次，维持 octomap 状态
        }],
        remappings=[('cloud_pcd', '/cloud_in')]
    )

    octomap_node = Node(
        package='octomap_server',
        executable='octomap_server_node',
        name='octomap_server',
        output='screen',
        parameters=[octomap_config_path],
        remappings=[('cloud_in', '/cloud_in'),
                    ('projected_map', '/map')
                    ]
    )

    # 也可以顺便把 RViz 节点加进来，自动打开查看结果
    rviz_node = Node(
        package='rviz2',
        executable='rviz2',
        name='rviz2',
        arguments=['-d', PathJoinSubstitution([FindPackageShare('nav2_bringup'), 'rviz', 'nav2_default_view.rviz'])],
        output='screen'
    )

    return LaunchDescription([
        pcd_file_arg,
        pcd_publisher_node,
        octomap_node,
        rviz_node  # 如果需要自动启动 RViz，可以取消注释这一行
    ])