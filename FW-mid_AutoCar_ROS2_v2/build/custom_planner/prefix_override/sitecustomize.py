import sys
if sys.prefix == '/usr':
    sys.real_prefix = sys.prefix
    sys.prefix = sys.exec_prefix = '/home/moyu/moyu_proj/FW-mid_ROS2_AutoCar_v2/install/custom_planner'
