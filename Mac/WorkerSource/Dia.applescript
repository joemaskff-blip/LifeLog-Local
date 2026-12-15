with timeout of 2 seconds
 tell application id "company.thebrowser.dia"
  if not running then return ""
  if (count of windows) is 0 then return ""
  set w to front window
  if not (visible of w) or (minimized of w) then return ""
  set t to active tab of w
  if loading of t then return ""
  set labelText to (name of w as text) & " " & (name of active profile of w as text) & " " & (title of t as text)
  ignoring case
   repeat with marker in {"incognito", "private", "隐身", "无痕", "隐私浏览", "私密浏览", "無痕", "私密瀏覽"}
    if labelText contains (contents of marker) then return ""
   end repeat
  end ignoring
  set linkText to URL of t as text
  if linkText contains linefeed or linkText contains return then return ""
  return linkText & linefeed & (title of t as text)
 end tell
end timeout
