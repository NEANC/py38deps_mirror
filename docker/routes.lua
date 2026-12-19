-- 仅路由公开的资源，索引指针和下载临时文件均在文档根之外。
local request = lighty.r
local attr = request.req_attr
local path = attr["uri.path"]
if attr["request.method"] ~= "GET" and attr["request.method"] ~= "HEAD" then
    request.resp_header["Allow"] = "GET, HEAD"
    return 405
end
if path == "/healthz" then return 0 end
local file = io.open("/var/lib/py38deps-mirror/current", "r")
if not file then
    request.resp_header["Retry-After"] = "60"
    return 503
end
local id = file:read("*l")
file:close()
if not id or not id:match("^%x+$") then return 503 end
if path == "/readyz" then return 0 end
if path:match("^/packages/%x+/[%w_.!+%-]+%.whl$") then
    request.resp_header["Cache-Control"] = "public, max-age=31536000, immutable"
    return 0
end
if path == "/" or path == "/flat/" or path == "/simple/" or path:match("^/simple/[%w%-]+/$") then
    request.resp_header["Cache-Control"] = "no-cache"
    attr["uri.path"] = "/snapshots/" .. id .. path .. "index.html"
    return 0
end
return 404
