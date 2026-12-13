把城市噪音录音放在这里。

index.html 的 CONFIG 里默认会找这几个文件（就是原型里的 4 段录音，直接拷进来即可）：
  car horn.m4a      -> 第 01 根管子
  ambulance.m4a     -> 第 02 根
  truck noise.m4a   -> 第 03 根
  construction.m4a  -> 第 04 根

其余管子目前用合成音。想换成录音：把文件放进来，再把 CONFIG.tubes 里对应那根的 sound.file 改成文件路径，例如 audio/city/05.mp3
找不到的文件会自动用合成音代替。
