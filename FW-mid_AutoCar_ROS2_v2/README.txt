【运行全流程】（注意调试车辆时要关闭遥控器！！！！）
车机端（ROS1） 进入对应工作环境
cd ~/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS1_v2
catkin_make
source devel/setup.bash

roslaunch fw_mid_ctrl driver.launch \
  can_interface:=can0 \
  allowed_sender_ip:=192.168.19.112（电脑无线网卡ip）
  
电脑端（ROS2）
终端1：小车雷达运行驱动
source install/setup.bash 
ros2 launch livox_ros_driver2 msg_MID360_launch.py
终端2：
source install/setup.bash
ros2 launch localizer localizer_launch.py
调用重定位
source install/setup.bash
ros2 service call /localizer/relocalize interface/srv/Relocalize \
"{pcd_path: '/home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground/map.pcd', x: 0.0, y: 0.0, z: 0.0, yaw: 0.0, pitch: 0.0, roll: 0.0}"
终端3： 
source install/setup.bash
ros2 launch ./bringup.launch.py vehicle_ip:=192.168.19.55 vehicle_port:=9999


【建图流程】
终端1：（原地等待几秒，等雷达初始化）
source install/setup.bash
ros2 launch livox_ros_driver2 msg_MID360_launch.py
终端2：建图（回车以后不要站在车的前面，低速控制）
source install/setup.bash
ros2 launch pgo pgo_launch.py
扫图建议：
1. 从你希望作为地图原点的位置开始
2. 雷达静止 5~10 秒，让 IMU 初始化稳定
3. 低速前进，速度建议 0.05~0.15 m/s
4. 尽量走闭环路线，最后回到起点附近
5. 经过所有以后要导航的区域
6. 转弯要慢，不要快速原地旋转
7. 尽量减少人走动、门开关、临时障碍物
终端3：保存地图
ros2 service list | grep pgo
如果出现/pgo/save_maps
保存地图ros2 service call /pgo/save_maps interface/srv/SaveMaps \
"{file_path: '/home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground', save_patches: true}"
保存后检查：find ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground -maxdepth 2 -type f
停止pgo
终端4：用 HBA 优化地图
source install/setup.bash
ros2 launch hba hba_launch.py
终端5：调用优化服务
source install/setup.bash
ros2 service call /hba/refine_map interface/srv/RefineMap \
"{maps_path: '/home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground'}"
完成后检查：ls -lh ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground
终端6：生成2d地图
先备份旧文件：
cd ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2

MAP_DIR=src/global_planner/maps/underground
BACKUP_DIR=map_backups/global_planner_underground/backup_$(date +%Y%m%d_%H%M%S)

mkdir -p "$MAP_DIR"
mkdir -p "$BACKUP_DIR"

cp ${MAP_DIR}/map_2d.* "$BACKUP_DIR"/ 2>/dev/null || true
运行转2d
source install/setup.bash
ros2 launch pcd2grid run_conversion.launch.py \
  pcd_file:=/home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground/map.pcd
运行ros2 topic echo /map --once，有结果输出证明成功
终端7：保存2d地图
mkdir -p /home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/global_planner/maps/underground

ros2 run nav2_map_server map_saver_cli \
  -t /map \
  -f /home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/global_planner/maps/underground/map_2d

重新编译
colcon build --packages-select global_planner --symlink-install
source install/setup.bash

【6.4工作记录】
车机端已准备好，电脑发送速度话题，调试通信和底盘
ros2 topic pub /cmd_vel geometry_msgs/msg/Twist \
"{linear: {x: 0.1, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: 0.0}}" -r 10
停止
ros2 topic pub /cmd_vel geometry_msgs/msg/Twist \
"{linear: {x: 0.0, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: 0.0}}" -r 10
在没有动态TF发送时，临时设置静态的TF
ros2 run tf2_ros static_transform_publisher 0 0 0 0 0 0 map base_link
新增了一个default_rviz，自动接入话题

在没有使用重定位时的工作流程
ros2 launch livox_ros_driver2 msg_MID360_launch.py
ros2 launch fastlio2 lio_launch.py
ros2 run tf2_ros static_transform_publisher 0 0 0 0 0 0 map lidar
ros2 launch custom_planner planner.launch.py vehicle_ip:=172.20.10.6


【安装GTSAM】
# 1. 切换到下载目录并拉取官方 4.2 稳定分支代码
git clone -b 4.2 https://github.com/borglab/gtsam.git
# 2. 进入目录并创建编译专属文件夹
cd gtsam && mkdir build && cd build
# 3. 使用 CMake 进行配置（这里特意开启了“使用系统自带Eigen”，能完美避开ROS冲突）
cmake -DGTSAM_BUILD_WITH_MARCH_NATIVE=OFF -DGTSAM_USE_SYSTEM_EIGEN=ON ..
# 4. 全火力编译并安装
make -j2
sudo make install
