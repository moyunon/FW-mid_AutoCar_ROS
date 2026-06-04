import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'custom_planner'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),

        # maps
        (os.path.join('share', package_name, 'maps', 'underground'), glob('maps/underground/*')),

        # launch
        (os.path.join('share', package_name, 'launch'), glob('launch/*.py')),

        # rviz
        (os.path.join('share', package_name, 'rviz'), glob('rviz/*.rviz')),
    ],
    install_requires=['setuptools', 'opencv-python', 'pyyaml', 'numpy'],
    zip_safe=True,
    maintainer='Your Name',
    maintainer_email='your_email@example.com',
    description='A* planner with Service interface and Launch file',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'astar_node = custom_planner.astar_node:main',
            'local_navigator_node = custom_planner.local_navigator_node:main',
            'cmd_vel_udp_sender = custom_planner.cmd_vel_udp_sender:main',
        ],
    },
)