package plg_security_sessionkill

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
	"github.com/mickael-kerjean/filestash/server/pkg/env"
	"github.com/mickael-kerjean/filestash/server/pkg/token"

	"github.com/gorilla/mux"
)

const testKey = "unit-test-secret-key-01234567890"

func setup() {
	env.SECRET_KEY_DERIVATE_FOR_USER = testKey
	boot = time.Now().Add(-time.Hour).Truncate(time.Second)
	idleMax = func() time.Duration { return idleCap }
	mu.Lock()
	revoked = map[string]time.Time{}
	mu.Unlock()
}

func cookieFor(t *testing.T, user string, at time.Time) *http.Cookie {
	t.Helper()
	b, _ := json.Marshal(map[string]string{"username": user, "timestamp": at.Format(time.RFC3339)})
	enc, err := EncryptString(env.SECRET_KEY_DERIVATE_FOR_USER, string(b))
	if err != nil {
		t.Fatal(err)
	}
	return &http.Cookie{Name: token.COOKIE_NAME_SESSION, Value: enc}
}

// call fait passer une requête dans le middleware ; reached dit si le handler réel a été atteint.
func call(method, path string, c *http.Cookie) (rec *httptest.ResponseRecorder, reached bool) {
	var mw func(HandlerFunc) HandlerFunc
	for _, m := range Hooks.Get.Middleware() {
		mw = m
	}
	h := mw(func(_ *App, res http.ResponseWriter, _ *http.Request) { reached = true })
	req := httptest.NewRequest(method, path, nil)
	if c != nil {
		req.AddCookie(c)
	}
	rec = httptest.NewRecorder()
	h(&App{}, rec, req)
	return rec, reached
}

func revokeCall(remote, body string, headers map[string]string) int {
	r := mux.NewRouter()
	for _, fn := range Hooks.Get.HttpEndpoint() {
		_ = fn(r)
	}
	req := httptest.NewRequest("POST", WithBase("/api/internal/revoke"), strings.NewReader(body))
	req.RemoteAddr = remote
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, req)
	return rec.Code
}

func TestLogoutRevokesExistingSessions(t *testing.T) {
	setup()
	old := cookieFor(t, "jdupont", time.Now().Add(-time.Minute))

	if _, reached := call("GET", "/api/files/ls", old); !reached {
		t.Fatal("une session valide doit passer")
	}
	if _, reached := call("DELETE", WithBase("/api/session"), old); !reached {
		t.Fatal("la déconnexion standard doit atteindre le handler")
	}
	if rec, reached := call("GET", "/api/files/ls", old); reached || rec.Code != http.StatusUnauthorized {
		t.Fatalf("cookie copié après déconnexion : atteint=%v code=%d, attendu refus 401", reached, rec.Code)
	}
	if _, reached := call("POST", "/api/files/cat", old); reached {
		t.Fatal("un envoi de fichier avec l'ancien cookie doit être refusé")
	}
	if _, reached := call("GET", "/api/files/ls", cookieFor(t, "jdupont", time.Now().Add(2*time.Second))); !reached {
		t.Fatal("une session ouverte après la déconnexion doit passer")
	}
	if _, reached := call("GET", "/api/files/ls", cookieFor(t, "mmartin", time.Now().Add(-time.Minute))); !reached {
		t.Fatal("la déconnexion d'un utilisateur ne doit pas toucher les autres")
	}
}

func TestRevokeRouteFromLoopbackRevokesLogin(t *testing.T) {
	setup()
	old := cookieFor(t, "Jdupont", time.Now().Add(-time.Minute))
	if code := revokeCall("127.0.0.1:40000", `{"login":"JDUPONT"}`, nil); code != http.StatusOK {
		t.Fatalf("révocation depuis la boucle locale : code=%d", code)
	}
	if _, reached := call("GET", "/api/files/ls", old); reached {
		t.Fatal("après révocation (casse ignorée), l'ancienne session doit être refusée")
	}
	if _, reached := call("POST", "/api/files/cat", old); reached {
		t.Fatal("un envoi de fichier avec l'ancien cookie doit être refusé")
	}
}

func TestRevokeRouteRefusesNonLoopbackAndProxied(t *testing.T) {
	setup()
	old := cookieFor(t, "jdupont", time.Now().Add(-time.Minute))
	for name, c := range map[string]int{
		"depuis le cœur":     revokeCall("10.0.1.85:50000", `{"login":"jdupont"}`, nil),
		"relayé (XFF)":       revokeCall("127.0.0.1:40000", `{"login":"jdupont"}`, map[string]string{"X-Forwarded-For": "1.2.3.4"}),
		"relayé (Forwarded)": revokeCall("127.0.0.1:40000", `{"login":"jdupont"}`, map[string]string{"Forwarded": "for=1.2.3.4"}),
		"adresse illisible":  revokeCall("n/a", `{"login":"jdupont"}`, nil),
	} {
		if c == http.StatusOK {
			t.Fatalf("%s : la route de révocation doit refuser", name)
		}
	}
	if _, reached := call("GET", "/api/files/ls", old); !reached {
		t.Fatal("un appel refusé ne doit rien révoquer")
	}
}

func TestRevokeRouteRefusesBadBody(t *testing.T) {
	setup()
	for _, b := range []string{``, `{}`, `{"login":"  "}`, `pas du json`} {
		if code := revokeCall("127.0.0.1:40000", b, nil); code == http.StatusOK {
			t.Fatalf("corps %q : refus attendu", b)
		}
	}
}

func TestIdleSessionIsRefused(t *testing.T) {
	setup()
	if _, reached := call("GET", "/api/files/ls", cookieFor(t, "u", time.Now().Add(-29*time.Minute))); !reached {
		t.Fatal("29 minutes d'inactivité : la session doit passer")
	}
	if _, reached := call("GET", "/api/files/ls", cookieFor(t, "u", time.Now().Add(-31*time.Minute))); reached {
		t.Fatal("31 minutes d'inactivité : la session doit être refusée")
	}
}

func TestIdleFollowsCookieTimeoutWhenShorter(t *testing.T) {
	setup()
	idleMax = func() time.Duration { return 10 * time.Minute }
	if _, reached := call("GET", "/api/files/ls", cookieFor(t, "u", time.Now().Add(-11*time.Minute))); reached {
		t.Fatal("un cookie_timeout de 10 minutes doit s'appliquer côté serveur")
	}
}

func TestActivityRenewsCookie(t *testing.T) {
	setup()
	rec, reached := call("GET", "/api/files/ls", cookieFor(t, "u", time.Now().Add(-5*time.Minute)))
	if !reached {
		t.Fatal("la session doit passer")
	}
	var renewed *http.Cookie
	for _, c := range rec.Result().Cookies() {
		if c.Name == token.COOKIE_NAME_SESSION {
			renewed = c
		}
	}
	if renewed == nil {
		t.Fatal("une session de 5 minutes doit être réémise")
	}
	s, ok := decode(func() *http.Request { r := httptest.NewRequest("GET", "/", nil); r.AddCookie(renewed); return r }())
	if !ok {
		t.Fatal("le cookie réémis doit être lisible")
	}
	ts, err := time.Parse(time.RFC3339, s["timestamp"])
	if err != nil || time.Since(ts) > 5*time.Second || s["username"] != "u" {
		t.Fatalf("horodatage ou identité faux après réémission : %v", s)
	}
	// Une session toute fraîche n'est pas réémise à chaque requête.
	rec, _ = call("GET", "/api/files/ls", cookieFor(t, "u", time.Now().Add(-10*time.Second)))
	for _, c := range rec.Result().Cookies() {
		if c.Name == token.COOKIE_NAME_SESSION {
			t.Fatal("pas de réémission sous une minute")
		}
	}
}

func TestRenewalNeverOutlivesRevocation(t *testing.T) {
	setup()
	old := cookieFor(t, "u", time.Now().Add(-5*time.Minute))
	rec, _ := call("GET", "/api/files/ls", old)
	var renewed *http.Cookie
	for _, c := range rec.Result().Cookies() {
		if c.Name == token.COOKIE_NAME_SESSION {
			renewed = c
		}
	}
	revoke("u")
	if _, reached := call("GET", "/api/files/ls", renewed); reached {
		t.Fatal("le cookie réémis avant la révocation doit être refusé après")
	}
	if _, reached := call("GET", "/api/files/ls", old); reached {
		t.Fatal("l'ancien cookie doit être refusé après la révocation")
	}
}

func TestSessionBeforeBootIsRefused(t *testing.T) {
	setup()
	boot = time.Now().Truncate(time.Second)
	if _, reached := call("GET", "/api/files/ls", cookieFor(t, "apres.redemarrage", time.Now().Add(-time.Minute))); reached {
		t.Fatal("une session antérieure au démarrage doit être refusée")
	}
}

func TestUnreadableTimestampIsRefused(t *testing.T) {
	setup()
	enc, err := EncryptString(env.SECRET_KEY_DERIVATE_FOR_USER, `{"username":"x"}`)
	if err != nil {
		t.Fatal(err)
	}
	if _, reached := call("GET", "/api/files/ls", &http.Cookie{Name: token.COOKIE_NAME_SESSION, Value: enc}); reached {
		t.Fatal("pas d'horodatage lisible : refus attendu, aucun repli permissif")
	}
}
