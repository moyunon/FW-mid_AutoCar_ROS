import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'local_planner'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.py')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='zaq',
    maintainer_email='2714300632@qq.com',
    description='Local path following with dynamic obstacle avoidance.',
    license='MIT',
    entry_points={
        'console_scripts': [
            'path_follower_node = local_planner.path_follower_node:main',
        ],
    },
)
