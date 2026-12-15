-- =============================================================================
-- rdp-intercept.lua
-- =============================================================================
-- Intercepte les reponses contenant un fichier .rdp servies par l'intranet
-- a travers ce reverse-proxy. Double effet :
--   1. Log le contenu brut (audit, debug)
--   2. Relaie vers credentials-api (/api/applications/guacamole-web/connections/actions/import) pour creer /
--      mettre a jour automatiquement la connexion dans Guacamole dans un
--      groupe partage "intranet-rdp".
--
-- Le corps de la reponse n'est PAS modifie : le navigateur recoit le .rdp
-- exactement comme l'intranet l'a envoye. L'appel a credentials-api est
-- asynchrone (ngx.timer.at) : une erreur cote API ne bloque pas la reponse.
-- =============================================================================

local _M = {}

-- -----------------------------------------------------------------------------
-- Detection : Content-Type application/x-rdp / application/rdp
--           ou Content-Disposition: attachment; filename="*.rdp"
-- -----------------------------------------------------------------------------
function _M.detect_rdp()
    local ct = ngx.header["Content-Type"] or ""
    local cd = ngx.header["Content-Disposition"] or ""
    if type(ct) == "table" then ct = ct[1] or "" end
    if type(cd) == "table" then cd = cd[1] or "" end

    if ct:lower():find("application/x%-rdp", 1, false)
       or ct:lower():find("application/rdp", 1, false) then
        return true
    end
    if cd:lower():find("%.rdp[\"']?") then
        return true
    end
    return false
end

-- -----------------------------------------------------------------------------
-- Phase header_filter : detecte si la reponse est un .rdp et prepare
-- l'accumulateur de chunks.
-- -----------------------------------------------------------------------------
function _M.on_header()
    if _M.detect_rdp() then
        ngx.ctx.rdp_intercept = true
        ngx.ctx.rdp_chunks = {}
        -- Ne rien modifier sur le body : nginx recalculera Content-Length
        -- automatiquement si besoin.
    end
end

-- -----------------------------------------------------------------------------
-- Phase body_filter : accumule les chunks ; sur eof, log + API call.
-- -----------------------------------------------------------------------------
function _M.on_body()
    if not ngx.ctx.rdp_intercept then return end

    local chunk = ngx.arg[1]
    local eof = ngx.arg[2]
    if chunk and #chunk > 0 then
        table.insert(ngx.ctx.rdp_chunks, chunk)
    end
    if not eof then return end

    local full_body = table.concat(ngx.ctx.rdp_chunks)
    local uri = ngx.var.request_uri or "?"
    local rhost = ngx.var.remote_addr or "?"
    local xfu = ngx.var.http_x_forwarded_user or "-"

    -- Log brut (niveau WARN pour qu'il sorte dans /var/log/nginx/error.log
    -- meme quand le niveau par defaut est "notice"). Taille affichee pour
    -- reperage rapide dans le log.
    ngx.log(ngx.WARN, string.format(
        "RDP_INTERCEPT uri=%s remote=%s user=%s size=%d\n---BEGIN---\n%s\n---END---",
        uri, rhost, xfu, #full_body, full_body
    ))

    -- Relais vers credentials-api : non bloquant via ngx.timer.at(0, ...)
    -- -> le client recoit la reponse pendant que l'API bosse.
    local ok, err = ngx.timer.at(0, _M.import_to_guac, full_body, uri, xfu)
    if not ok then
        ngx.log(ngx.ERR, "RDP_INTERCEPT timer creation failed: ", err)
    end
end

-- -----------------------------------------------------------------------------
-- Background task : POST vers credentials-api
-- -----------------------------------------------------------------------------
function _M.import_to_guac(premature, rdp_content, source_uri, xfu)
    if premature then return end

    local ok_http, http = pcall(require, "resty.http")
    if not ok_http then
        ngx.log(ngx.ERR, "RDP_INTERCEPT resty.http not available: ", tostring(http))
        return
    end
    local ok_json, cjson = pcall(require, "cjson.safe")
    if not ok_json then
        ngx.log(ngx.ERR, "RDP_INTERCEPT cjson.safe not available: ", tostring(cjson))
        return
    end

    local httpc = http.new()
    httpc:set_timeout(5000)

    local body = cjson.encode({
        rdp_content = rdp_content,
        source_uri = source_uri,
        triggered_by = xfu,
    })

    local res, err = httpc:request_uri("http://credentials-api:5000/api/applications/guacamole-web/connections/actions/import", {
        method = "POST",
        body = body,
        headers = {
            ["Content-Type"] = "application/json",
            ["X-Intranet-Proxy-Secret"] = os.getenv("INTRANET_PROXY_SHARED_SECRET") or "",
        },
    })

    if not res then
        ngx.log(ngx.ERR, "RDP_INTERCEPT api call failed: ", err or "unknown")
        return
    end

    if res.status >= 400 then
        ngx.log(ngx.ERR, "RDP_INTERCEPT api HTTP ", res.status, ": ", res.body or "")
    else
        ngx.log(ngx.INFO, "RDP_INTERCEPT api OK (status=", res.status, "): ", res.body or "")
    end
end

return _M
