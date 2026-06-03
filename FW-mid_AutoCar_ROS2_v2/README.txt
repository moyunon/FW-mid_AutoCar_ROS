车机端（ROS1）
终端 1：启动总机 roscore
终端 2：启动底盘 CAN 驱动节点
source devel/setup.bash
rosrun fw_mid_ctrl can_driver_node.py _can_interface:=can0
终端 3：启动无线局域网数据传输
source devel/setup.bash
rosrun fw_mid_ctrl socket_receiver_node.py

电脑端（ROS2）
终端1：小车雷达运行驱动
source install/setup.bash 
ros2 launch livox_ros_driver2 msg_MID360_launch.py

source install/setup.bash
ros2 launch fastlio2 lio_launch.py


source install/setup.bash
ros2 launch localizer localizer_launch.py

ros2 service call /localizer/relocalize interface/srv/Relocalize "{\"pcd_path\": \"/home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/src/hba/maps/underground/map.pcd", \"x\": 0.0, \"y\": 0.0, \"z\": 0.0, \"yaw\": 0.0, \"pitch\": 0.0, \"roll\": 0.0}"
终端2： 
source install/setup.bash
ros2 launch custom_planner planner.launch.py
终端3：数据发送端
python3 ros2_sender.py









运行建图脚本
source install/setup.bash 
ros2 launch pgo pgo_launch.py
保存地图
source install/setup.bash 
ros2 service call /pgo/save_maps interface/srv/SaveMaps "{file_path: './src/hba/maps/underground', save_patches: true}"
优化地图
source install/setup.bash 
ros2 launch hba hba_launch.py
ros2 service call /hba/refine_map interface/srv/RefineMap "{"maps_path": "./src/hba/maps/underground"}"（看上去2D是因为没有修改视图方式，需手动设置）
3D转为2D栅格地图
source install/setup.bash
ros2 launch pcd2grid run_conversion.launch.py(图片的路径在launch代码中更改）
保存2D地图
source install/setup.bash
ros2 run nav2_map_server map_saver_cli -t /map -f ~/code/Auto_Car/ws_livox/src/pcd2grid/maps/underground/map_2d
安装 Nav2 核心包：sudo apt install ros-humble-navigation2 ros-humble-nav2-bringup ros-humble-nav2-simple-commander
ros launch customer_planner planner.launch.py
ros2 service call /astar_planner_node/get_plan nav_msgs/srv/GetPlan "{
  start: {header: {frame_id: 'map'}, pose: {position: {x: 0.0, y: 0.0, z: 0.0}}},
  goal: {header: {frame_id: 'map'}, pose: {position: {x: 20.0, y: 20.0, z: 0.0}}},
  tolerance: 0.1
}"

安装GTSAM
# 1. 切换到下载目录并拉取官方 4.2 稳定分支代码
git clone -b 4.2 https://github.com/borglab/gtsam.git
# 2. 进入目录并创建编译专属文件夹
cd gtsam && mkdir build && cd build
# 3. 使用 CMake 进行配置（这里特意开启了“使用系统自带Eigen”，能完美避开ROS冲突）
cmake -DGTSAM_BUILD_WITH_MARCH_NATIVE=OFF -DGTSAM_USE_SYSTEM_EIGEN=ON ..
# 4. 全火力编译（调用你电脑的所有 CPU 核心）并安装
make -j$(nproc)
sudo make install
