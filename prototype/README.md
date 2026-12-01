# Prototype — Lumen 1.1 原型前端（从 APK 原样解出）

`index.html` 是从用户提供的 `Lumen-1.1.apk` 里 `assets/index.html` 原样解出来的，
未做任何修改（44,592 字节，含 CRLF 换行）。

- APK：25 KB，包名 `com.lumen.agent`，壳只做一件事：用 WebView 加载这个文件。
- 这个文件就是全部前端：四页（对话 / 任务 / 连接器 / 我的）、写死的假回复、
  写死的任务和数字，没有后端、没有真模型、没有存储。
- `apps/web/index.html` 是在它基础上接了真实后端接口的版本，两者不同，
  不要把这个原型文件当成当前前端。

APK 本身是二进制文件，没有随仓库一起上传；要复现解包：
`unzip Lumen-1.1.apk assets/index.html`。
