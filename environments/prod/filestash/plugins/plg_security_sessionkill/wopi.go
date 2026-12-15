// Garde des routes WOPI de plg_editor_wopi (édition bureautique par Euro-Office).
//
// Ces routes sont déclarées avec leur propre chaîne de middlewares, sans PluginInjector :
// le middleware du plugin (index.go) ne s'y applique pas. La garde est posée sur le routeur
// (mux Use) : elle voit toutes les routes, quel que soit l'ordre d'enregistrement des plugins.
//
// Jeton WOPI dédié. En amont, la page d'iframe transmet à l'éditeur le cookie de session
// lui-même comme access_token (handler.go, IframeContentHandler : ctx.Authorization), et
// Filestash accepte ce jeton en paramètre `authorization` sur toutes ses routes
// (pkg/token/propagation.go) : l'éditeur, ses journaux et le flux en clair vers Filestash
// détenaient la session entière, identifiants du partage compris. La garde remplace ce
// jeton, dans la page, par un jeton aléatoire lié à un seul document (le path64 du WOPISrc
// de la même page) et à une durée bornée ; la session ne quitte plus Filestash.
//
//   - /api/wopi/iframe (navigateur, cookie) : mêmes règles que toute requête authentifiée,
//     puis substitution du jeton. Session présente dans la page sans WOPISrc lisible : refus,
//     la session ne sort jamais.
//   - /api/wopi/files/<path64>... (Euro-Office) : seul un jeton dédié est accepté, pour son
//     document. La session qu'il représente est refusée si elle est antérieure au démarrage
//     ou révoquée. L'inactivité n'y est pas appliquée : une édition longue enregistre sans
//     que l'utilisateur touche à Filestash ; la durée du jeton borne le reste.
//   - POST /api/wopi/files/<path64>/contents (enregistrement) : passe par le sas, actif dès
//     que le déploiement pose ses trois chemins (airlock.go), comme pour /api/files/save.
//
// Aucun repli : un access_token qui n'est pas un jeton dédié vivant, pour ce document, est
// refusé — session brute et WOPI par lien de partage compris.
package plg_security_sessionkill

import (
	"bytes"
	"crypto/rand"
	"encoding/base64"
	"html"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
	"github.com/mickael-kerjean/filestash/server/pkg/token"

	"github.com/gorilla/mux"
)

// wopiGrantTTL borne la vie d'un jeton dédié : une journée de travail sur un même document.
// Variable pour les tests.
var wopiGrantTTL = 10 * time.Hour

type wopiGrant struct {
	session string // cookie de session, jamais transmis hors de Filestash
	path64  string // identifiant WOPI du seul document autorisé
	expires time.Time
}

var (
	grantsMu sync.Mutex
	grants   = map[string]wopiGrant{}
)

// mintGrant émet un jeton dédié et purge les jetons expirés.
func mintGrant(session, path64 string) (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	tok := base64.RawURLEncoding.EncodeToString(b)
	now := time.Now()
	grantsMu.Lock()
	defer grantsMu.Unlock()
	for k, g := range grants {
		if now.After(g.expires) {
			delete(grants, k)
		}
	}
	grants[tok] = wopiGrant{session: session, path64: path64, expires: now.Add(wopiGrantTTL)}
	return tok, nil
}

// lookupGrant rend le jeton dédié s'il est vivant et lié à ce document.
func lookupGrant(tok, path64 string) (wopiGrant, bool) {
	grantsMu.Lock()
	defer grantsMu.Unlock()
	g, ok := grants[tok]
	if !ok || time.Now().After(g.expires) || g.path64 != path64 {
		return wopiGrant{}, false
	}
	return g, true
}

func wopiGuard(next http.Handler) http.Handler {
	return http.HandlerFunc(func(res http.ResponseWriter, req *http.Request) {
		switch {
		case req.URL.Path == WithBase("/api/wopi/iframe"):
			if s, ok := decode(req); ok {
				valid, renewed := check(s)
				if !valid {
					token.Clear(res, req)
					SendErrorResult(res, ErrNotAuthorized)
					return
				}
				if renewed != "" {
					token.Inject(res, req, renewed)
				}
			}
			wopiIframe(res, req, next)
		case strings.HasPrefix(req.URL.Path, WithBase("/api/wopi/files/")):
			path64 := mux.Vars(req)["path64"]
			g, ok := lookupGrant(req.URL.Query().Get("access_token"), path64)
			if !ok {
				Log.Warning("AUDIT action[wopi_refused] reason[token] path[%s]", wopiPath(path64))
				SendErrorResult(res, ErrNotAuthorized)
				return
			}
			s, ok := decodeToken(g.session)
			if !ok || !wopiAlive(s) {
				Log.Warning("AUDIT action[wopi_refused] reason[session] user[%s]", identity(s))
				SendErrorResult(res, ErrNotAuthorized)
				return
			}
			// plg_editor_wopi lit la session dans access_token : elle lui est rendue ici, côté
			// serveur, sans avoir quitté Filestash.
			q := req.URL.Query()
			q.Set("access_token", g.session)
			req.URL.RawQuery = q.Encode()
			// L'enregistrement (POST .../contents, seule écriture routée par plg_editor_wopi) passe
			// par le sas, comme /api/files/save. Les autres POST WOPI (verrous) ne portent pas de fichier.
			if c, on := airlock(); on && req.Method == http.MethodPost && strings.HasSuffix(req.URL.Path, "/contents") {
				handleUpload(c, s, wopiPath(path64), res, req, next.ServeHTTP)
				return
			}
			next.ServeHTTP(res, req)
		default:
			next.ServeHTTP(res, req)
		}
	})
}

// bufferedResponse retient la réponse de la page d'iframe pour en remplacer le jeton.
type bufferedResponse struct {
	header http.Header
	code   int
	body   bytes.Buffer
}

func (b *bufferedResponse) Header() http.Header         { return b.header }
func (b *bufferedResponse) Write(p []byte) (int, error) { return b.body.Write(p) }
func (b *bufferedResponse) WriteHeader(code int)        { b.code = code }

var formAction = regexp.MustCompile(`action="([^"]*)"`)

// wopiIframe sert la page d'iframe amont en y remplaçant la session par un jeton dédié.
func wopiIframe(res http.ResponseWriter, req *http.Request, next http.Handler) {
	buf := &bufferedResponse{header: http.Header{}, code: http.StatusOK}
	next.ServeHTTP(buf, req)
	body := buf.body.Bytes()
	session := token.From(req)
	if session != "" && bytes.Contains(body, []byte(session)) {
		path64, ok := iframePath64(body)
		if !ok {
			Log.Warning("AUDIT action[wopi_refused] reason[iframe_wopisrc]")
			SendErrorResult(res, ErrNotValid)
			return
		}
		tok, err := mintGrant(session, path64)
		if err != nil {
			SendErrorResult(res, err)
			return
		}
		body = bytes.ReplaceAll(body, []byte(session), []byte(tok))
	}
	for k, v := range buf.header {
		res.Header()[k] = append(res.Header()[k], v...)
	}
	res.Header().Set("Content-Length", strconv.Itoa(len(body)))
	res.WriteHeader(buf.code)
	res.Write(body)
}

// iframePath64 lit l'identifiant WOPI du document dans le formulaire de la page amont
// (action = adresse de l'éditeur, paramètre WOPISrc = .../api/wopi/files/<path64>).
func iframePath64(body []byte) (string, bool) {
	m := formAction.FindSubmatch(body)
	if m == nil {
		return "", false
	}
	u, err := url.Parse(html.UnescapeString(string(m[1])))
	if err != nil {
		return "", false
	}
	src := u.Query().Get("WOPISrc")
	i := strings.Index(src, "/api/wopi/files/")
	if i < 0 {
		return "", false
	}
	path64 := src[i+len("/api/wopi/files/"):]
	if path64 == "" || strings.ContainsAny(path64, "/?#") {
		return "", false
	}
	return path64, true
}

// wopiAlive : session ni antérieure au démarrage ni révoquée (pas de contrôle d'inactivité).
func wopiAlive(s map[string]string) bool {
	ts, err := time.Parse(time.RFC3339, s["timestamp"])
	if err != nil {
		return false
	}
	mu.Lock()
	defer mu.Unlock()
	return !endedLocked(s, ts)
}

// wopiPath extrait le chemin du fichier de l'identifiant WOPI de Filestash
// (<id>::<base64url(chemin)>[::<partage>]) ; "" si illisible (le nom au sas reste unique).
func wopiPath(path64 string) string {
	parts := strings.Split(path64, "::")
	if len(parts) < 2 {
		return ""
	}
	b, err := base64.URLEncoding.DecodeString(parts[1])
	if err != nil {
		return ""
	}
	return string(b)
}
