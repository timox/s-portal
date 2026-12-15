// Package plg_security_sessionkill borne la vie d'une session Filestash et rend sa
// fin effective côté serveur.
//
// Le cookie de session de Filestash est chiffré et sans état serveur : l'effacer dans
// le navigateur n'invalide pas un cookie déjà copié, et son âge n'est pas borné côté
// serveur au-delà d'un an (pkg/session/from.go). Ce plugin ajoute trois règles :
//
//   - Inactivité : une session sans activité depuis plus de idleMax (au plus 30 minutes,
//     et jamais plus que general.cookie_timeout) est refusée. Toute requête authentifiée
//     repousse l'échéance : le cookie est réémis avec un horodatage frais.
//   - Révocation : une session émise avant la déconnexion de son identité est refusée.
//     Déclencheurs : DELETE /api/session (déconnexion standard de Filestash) et
//     POST /api/internal/revoke, appelé par l'agent de la VM à la déconnexion du
//     portail (cascade de DELETE /api/users/{login}/sessions).
//
// Et l'ouverture de session par le portail (open.go) : POST /api/internal/open.
//   - Démarrage : une session émise avant le démarrage du processus est refusée.
//
// Les routes /api/internal/* n'acceptent que la boucle locale de la VM, c'est-à-dire
// l'agent : aucun secret partagé. Une requête relayée par un proxy est refusée.
//
// Les routes WOPI de plg_editor_wopi (édition bureautique) n'appellent pas PluginInjector :
// le middleware du plugin ne les voit pas. wopi.go les garde au niveau du routeur.
package plg_security_sessionkill

import (
	"encoding/json"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
	"github.com/mickael-kerjean/filestash/server/pkg/env"
	"github.com/mickael-kerjean/filestash/server/pkg/token"

	"github.com/gorilla/mux"
)

const (
	idleCap      = 30 * time.Minute // plafond d'inactivité, quelle que soit la configuration
	refreshAfter = time.Minute      // le cookie n'est réémis que si son horodatage a plus d'une minute
)

var (
	mu      sync.Mutex
	revoked = map[string]time.Time{}
	// shortcut: le registre est en mémoire, un redémarrage l'efface. Toute session
	// émise avant le démarrage du processus est donc refusée (boot), ce qui tient le
	// principe au prix d'une reconnexion après redémarrage. Une seule instance.
	boot = time.Now().Truncate(time.Second)

	// idleMax = min(general.cookie_timeout, idleCap). Variable pour les tests.
	idleMax = func() time.Duration {
		d := time.Duration(Config.Get("general.cookie_timeout").Int()) * time.Minute
		if d <= 0 || d > idleCap {
			return idleCap
		}
		return d
	}
)

func identity(s map[string]string) string {
	id := s["username"]
	if id == "" {
		id = s["user"]
	}
	return strings.ToLower(id)
}

// decode lit la session du cookie ; ok=false si absent ou illisible.
func decode(req *http.Request) (map[string]string, bool) {
	return decodeToken(token.From(req))
}

// decodeToken déchiffre une session (valeur du cookie, ou access_token WOPI qui en est la copie).
func decodeToken(raw string) (map[string]string, bool) {
	if raw == "" {
		return nil, false
	}
	plain, err := DecryptString(env.SECRET_KEY_DERIVATE_FOR_USER, raw)
	if err != nil {
		return nil, false
	}
	var s map[string]string
	if json.Unmarshal([]byte(plain), &s) != nil {
		return nil, false
	}
	return s, true
}

// check décide du sort d'une session. ok=false : à refuser. renewed != "" : valeur
// chiffrée à réémettre en cookie (activité). Le refus et l'horodatage frais sont
// décidés sous le même verrou que la révocation, ce qui interdit de renouveler une
// session au-delà de la révocation de son identité.
func check(s map[string]string) (ok bool, renewed string) {
	ts, err := time.Parse(time.RFC3339, s["timestamp"])
	if err != nil {
		return false, "" // pas d'horodatage lisible : on refuse, aucun repli permissif
	}
	now := time.Now().Truncate(time.Second)
	mu.Lock()
	defer mu.Unlock()
	if endedLocked(s, ts) || now.Sub(ts) > idleMax() {
		return false, ""
	}
	if now.Sub(ts) < refreshAfter {
		return true, ""
	}
	next := make(map[string]string, len(s))
	for k, v := range s {
		next[k] = v
	}
	next["timestamp"] = now.Format(time.RFC3339)
	b, err := json.Marshal(next)
	if err != nil {
		return true, ""
	}
	enc, err := EncryptString(env.SECRET_KEY_DERIVATE_FOR_USER, string(b))
	if err != nil {
		return true, ""
	}
	return true, enc
}

// endedLocked : session émise avant le démarrage du processus ou avant la révocation de son
// identité. À appeler sous mu.
func endedLocked(s map[string]string, ts time.Time) bool {
	if ts.Before(boot) {
		return true
	}
	at, found := revoked[identity(s)]
	return found && !ts.After(at)
}

func revoke(id string) {
	if id == "" {
		return
	}
	mu.Lock()
	revoked[id] = time.Now().Truncate(time.Second)
	mu.Unlock()
}

// fromLoopback : la connexion TCP vient de la boucle locale et n'a pas été relayée.
func fromLoopback(req *http.Request) bool {
	if req.Header.Get("X-Forwarded-For") != "" || req.Header.Get("Forwarded") != "" {
		return false
	}
	host, _, err := net.SplitHostPort(req.RemoteAddr)
	if err != nil {
		return false
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

func handleRevoke(res http.ResponseWriter, req *http.Request) {
	if !fromLoopback(req) {
		SendErrorResult(res, ErrNotAllowed)
		return
	}
	var body struct {
		Login string `json:"login"`
	}
	if json.NewDecoder(http.MaxBytesReader(res, req.Body, 1024)).Decode(&body) != nil || strings.TrimSpace(body.Login) == "" {
		SendErrorResult(res, ErrNotValid)
		return
	}
	revoke(strings.ToLower(strings.TrimSpace(body.Login)))
	SendSuccessResult(res, map[string]bool{"revoked": true})
}

func init() {
	Hooks.Register.HttpEndpoint(func(r *mux.Router) error {
		r.HandleFunc(WithBase("/api/internal/revoke"), handleRevoke).Methods("POST")
		r.HandleFunc(WithBase("/api/internal/open"), handleOpen).Methods("POST")
		r.Use(wopiGuard)
		return nil
	})
	Hooks.Register.Middleware(func(next HandlerFunc) HandlerFunc {
		return func(app *App, res http.ResponseWriter, req *http.Request) {
			s, ok := decode(req)
			if !ok {
				next(app, res, req)
				return
			}
			if req.Method == http.MethodDelete && req.URL.Path == WithBase("/api/session") {
				revoke(identity(s))
				next(app, res, req) // la déconnexion standard efface le cookie
				return
			}
			valid, renewed := check(s)
			if !valid {
				token.Clear(res, req)
				SendErrorResult(res, ErrNotAuthorized)
				return
			}
			if renewed != "" {
				token.Inject(res, req, renewed)
			}
			if c, on := airlock(); on && isUpload(req) {
				handleUpload(c, s, req.URL.Query().Get("path"), res, req, func(res http.ResponseWriter, req *http.Request) {
					next(app, res, req)
				})
				return
			}
			next(app, res, req)
		}
	})
}
