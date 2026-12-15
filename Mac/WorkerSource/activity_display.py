"""Chinese presentation of integer milliseconds. Never change metric values."""
def duration_cn(milliseconds):
    if milliseconds is None or isinstance(milliseconds, bool) or not isinstance(milliseconds, int):
        return '未知'
    if milliseconds == 0:
        return '0 秒'
    prefix='−' if milliseconds<0 else ''
    seconds=abs(milliseconds)//1000
    if seconds == 0:
        return prefix+'不到 1 秒'
    if seconds<60:
        return prefix+f'{seconds} 秒'
    minutes=seconds//60
    if minutes<60:
        remainder=seconds%60
        return prefix+f'{minutes} 分钟'+(f' {remainder} 秒' if remainder else '')
    hours,minutes=divmod(minutes,60)
    return prefix+f'{hours} 小时'+(f' {minutes} 分' if minutes else '')
