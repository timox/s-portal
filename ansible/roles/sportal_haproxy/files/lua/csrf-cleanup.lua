-- Purge des cookies CSRF d'oauth2-proxy une fois la connexion établie.
--
-- Avec cookie_csrf_per_request = true, oauth2-proxy pose un cookie
-- _oauth2_proxy_<nonce>_csrf par début de connexion, et ne retire au retour
-- de Keycloak que celui du flux qui aboutit. Les cookies des flux parallèles
-- (onglets, appels en arrière-plan sur session expirée) restent jusqu'à leur
-- expiration et partent avec chaque requête vers tout le domaine.
--
-- Appelé en réponse au /oauth2/callback réussi (session posée) et au
-- /oauth2/sign_out (déconnexion) : chaque
-- cookie CSRF présent dans la requête reçoit un Set-Cookie d'effacement,
-- avec les attributs de oauth2-proxy (Path=/, Domain=<domaine du cookie>).
-- Les en-têtes Cookie de la requête sont capturés en phase requête
-- (capture-cookies) : ils ne sont plus lisibles en phase réponse, et req.fhdr
-- ne rendrait que la dernière occurrence quand le client en envoie plusieurs.
core.register_action("capture-cookies", { "http-req" }, function(txn)
    local values = txn.http:req_get_headers()["cookie"]
    if not values then
        return
    end
    local all = {}
    for _, v in pairs(values) do
        all[#all + 1] = v
    end
    txn:set_var("txn.oauth_cb_cookies", table.concat(all, "; "))
end)

core.register_action("clear-csrf-cookies", { "http-res" }, function(txn, domain)
    local cookies = txn:get_var("txn.oauth_cb_cookies")
    if not cookies then
        return
    end
    local seen = {}
    for name in string.gmatch(cookies, "([^=;%s]+)=") do
        if not seen[name] and string.match(name, "^_oauth2_proxy_.+_csrf$") then
            seen[name] = true
            txn.http:res_add_header("set-cookie", name ..
                "=; Path=/; Domain=" .. domain .. "; Max-Age=0; HttpOnly; Secure; SameSite=Lax")
        end
    end
end, 1)
