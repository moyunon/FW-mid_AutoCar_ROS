import sys
if sys.prefix == '/usr':
    sys.real_prefix = sys.prefix
    sys.prefix = sys.exec_prefix = '/home/moyu/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2/install/custom_planner'
