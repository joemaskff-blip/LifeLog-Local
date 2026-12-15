"""Fail-closed Linux CPU benchmark wrapper: no sockets in parent or helpers."""
import ctypes
import errno
import os
import runpy
import socket
import sys
from pathlib import Path

TARGETS={'bench_cp17.py','bench_cp17_qwen_linux.py'}


def block_network():
    if sys.platform!='linux':
        raise RuntimeError('an independently blocked Linux environment is required')
    os.environ['ORT_DISABLE_TELEMETRY']='1'
    lib=ctypes.CDLL('libseccomp.so.2')
    lib.seccomp_init.argtypes=[ctypes.c_uint32]
    lib.seccomp_init.restype=ctypes.c_void_p
    lib.seccomp_load.argtypes=[ctypes.c_void_p]
    lib.seccomp_release.argtypes=[ctypes.c_void_p]
    lib.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p]
    lib.seccomp_rule_add.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_int,ctypes.c_uint]
    context=lib.seccomp_init(0x7fff0000)
    if not context:raise RuntimeError('could not initialize no-network filter')
    try:
        for name in (b'socket',b'socketpair',b'connect',b'bind',b'listen',
                     b'accept',b'accept4',b'sendto',b'sendmsg',b'sendmmsg',b'io_uring_setup'):
            code=lib.seccomp_syscall_resolve_name(name)
            if code<0 or lib.seccomp_rule_add(context,0x00050000|errno.EPERM,code,0)!=0:
                raise RuntimeError('the required denial rule could not be installed: '+name.decode())
        if lib.seccomp_load(context)!=0:
            raise RuntimeError('network filter failed; benchmark was not started')
    finally:
        lib.seccomp_release(context)
    # Probe cannot connect anywhere; it only verifies that opening sockets fails.
    for family in (socket.AF_INET,socket.AF_INET6,socket.AF_UNIX):
        try:
            probe=socket.socket(family,socket.SOCK_STREAM)
        except PermissionError:
            continue
        else:
            probe.close()
            raise RuntimeError('network denial probe did not reject socket creation')
    print('Kernel seccomp denied IPv4/IPv6/Unix sockets; filter inherited by helpers; ORT telemetry disabled before import.',
          file=sys.stderr,flush=True)


if __name__=='__main__':
    if len(sys.argv)<2 or sys.argv[1] not in TARGETS:
        raise SystemExit('specify the CP17 BGE or Qwen benchmark')
    target=Path(__file__).resolve().with_name(sys.argv[1])
    block_network()
    sys.argv=sys.argv[1:]
    runpy.run_path(str(target),run_name='__main__')
