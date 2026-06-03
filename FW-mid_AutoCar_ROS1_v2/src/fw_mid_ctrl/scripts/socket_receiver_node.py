#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""UDP JSON receiver on the vehicle computer.

Receives FW-mid command JSON from the ROS2 PC and republishes it inside ROS1 as:
  /fw_mid/command_dict std_msgs/String
"""

import json
import socket

import rospy
from std_msgs.msg import String


REQUIRED_NUMERIC_KEYS = ('vx', 'vy', 'wz')


def validate_and_normalize(raw: bytes) -> str:
    text = raw.decode('utf-8').strip()
    cmd = json.loads(text)

    gear = int(cmd.get('gear', 6))
    vx = float(cmd.get('vx', 0.0))
    vy = float(cmd.get('vy', 0.0))
    wz = float(cmd.get('wz', 0.0))  # degree/s for FW-mid CAN driver

    return json.dumps({'gear': gear, 'vx': vx, 'vy': vy, 'wz': wz}, separators=(',', ':'))


def ros1_socket_receiver() -> None:
    rospy.init_node('ros1_socket_receiver', anonymous=False)

    bind_ip = rospy.get_param('~bind_ip', '0.0.0.0')
    bind_port = int(rospy.get_param('~bind_port', 9999))
    allowed_sender_ip = rospy.get_param('~allowed_sender_ip', '')

    pub = rospy.Publisher('/fw_mid/command_dict', String, queue_size=10)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind_ip, bind_port))
    sock.settimeout(0.2)

    rospy.loginfo(
        'ROS1 UDP receiver ready: %s:%d, allowed_sender_ip=%s',
        bind_ip,
        bind_port,
        allowed_sender_ip or 'any',
    )

    while not rospy.is_shutdown():
        try:
            data, addr = sock.recvfrom(1024)
            sender_ip = addr[0]

            if allowed_sender_ip and sender_ip != allowed_sender_ip:
                rospy.logwarn_throttle(1.0, 'Ignore UDP packet from unexpected IP: %s', sender_ip)
                continue

            json_str = validate_and_normalize(data)
            pub.publish(String(data=json_str))
            rospy.logdebug('RX from %s: %s', sender_ip, json_str)

        except socket.timeout:
            continue
        except json.JSONDecodeError as exc:
            rospy.logwarn('Invalid JSON command: %s', exc)
        except UnicodeDecodeError as exc:
            rospy.logwarn('Invalid UTF-8 command: %s', exc)
        except Exception as exc:
            rospy.logerr('UDP receiver error: %s', exc)


if __name__ == '__main__':
    try:
        ros1_socket_receiver()
    except rospy.ROSInterruptException:
        pass
