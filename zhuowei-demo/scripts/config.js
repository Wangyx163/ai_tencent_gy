/* ============================================================
   部署接口配置（Vercel 纯静态前端 + 魔搭创空间 Docker 后端）
   ------------------------------------------------------------
   · 同源部署（本地 serve_demo.py 或直接访问魔搭创空间）：保持 "" 即可。
   · Vercel 分离部署：
       方法 A（推荐，全员免配置直接可用）：把下面 DEFAULT_API_BASE 改成
       你的魔搭创空间直链，例如：
         "https://wangyx163-ai-tencent-gy.ms.show"
       方法 B（免改代码，在线绑定）：部署到 Vercel 后打开网页，按首页
       顶部提示栏贴入魔搭创空间地址（支持贴入 /studios/... 或 .ms.show 链接），
       或直接访问 https://你的vercel域名/?api=https://你的魔搭域名.ms.show
   ============================================================ */

export const DEFAULT_API_BASE = "https://doubanifw-zhuowei-moda.ms.show";
export const DEFAULT_ACCESS_TOKEN = "";
