"""Attach a controlling terminal after setsid and replace this helper with Bash."""
import fcntl
import os
import sys
import termios


if __name__ == '__main__':
    workdir_fd = int(sys.argv[1])
    os.fchdir(workdir_fd)
    os.close(workdir_fd)
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    os.execv('/bin/bash', ['/bin/bash', '--noprofile', '--norc', '-i'])
