package plg_security_sessionkill

import (
	"encoding/base64"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
	"github.com/mickael-kerjean/filestash/server/pkg/token"

	"github.com/gorilla/mux"
)

// wopiRouter : routeur du plugin (garde comprise) et routes WOPI déclarées comme le fait
// plg_editor_wopi, sans PluginInjector. saved reçoit le corps arrivé au handler d'écriture.
func wopiRouter(reached *bool, saved *string) *mux.Router {
	r := mux.NewRouter()
	for _, fn := range Hooks.Get.HttpEndpoint() {
		_ = fn(r)
	}
	h := func(res http.ResponseWriter, req *http.Request) {
		*reached = true
		b, _ := io.ReadAll(req.Body)
		*saved = string(b)
	}
	r.HandleFunc(WithBase("/api/wopi/iframe"), h).Methods("GET")
	r.HandleFunc(WithBase("/api/wopi/files/{path64}"), h).Methods("GET")
	r.HandleFunc(WithBase("/api/wopi/files/{path64}/contents"), h).Methods("GET")
	r.HandleFunc(WithBase("/api/wopi/files/{path64}/contents"), h).Methods("POST")
	r.HandleFunc(WithBase("/api/files/ls"), h).Methods("GET")
	return r
}

func wopiID(path string) string {
	return "sessionid::" + base64.URLEncoding.EncodeToString([]byte(path))
}

// grantFor émet le jeton dédié qu'aurait reçu Euro-Office pour le document des tests.
func grantFor(t *testing.T, session string) string {
	t.Helper()
	tok, err := mintGrant(session, wopiID("/Service/budget 2027.xlsx"))
	if err != nil {
		t.Fatal(err)
	}
	return tok
}

func wopiCall(t *testing.T, method, suffix, accessToken, body string) (rec *httptest.ResponseRecorder, reached bool, saved string) {
	t.Helper()
	u := WithBase("/api/wopi/files/") + wopiID("/Service/budget 2027.xlsx") + suffix
	if accessToken != "" {
		u += "?access_token=" + url.QueryEscape(accessToken)
	}
	req := httptest.NewRequest(method, u, strings.NewReader(body))
	rec = httptest.NewRecorder()
	wopiRouter(&reached, &saved).ServeHTTP(rec, req)
	return rec, reached, saved
}

func TestWopiSaveGoesThroughAirlockWhenClean(t *testing.T) {
	d := airlockSetup(t, "5")
	fakeScanner(d, "CLEAN")
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	rec, reached, saved := wopiCall(t, "POST", "/contents", grantFor(t, tok), "classeur modifie")
	if !reached || saved != "classeur modifie" {
		t.Fatalf("enregistrement propre : atteint=%v contenu=%q code=%d", reached, saved, rec.Code)
	}
}

func TestWopiSaveInfectedIsRefusedAndNotWritten(t *testing.T) {
	d := airlockSetup(t, "5")
	fakeScanner(d, "INFECTED")
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	rec, reached, _ := wopiCall(t, "POST", "/contents", grantFor(t, tok), "X5O!P%@AP")
	if reached || rec.Code != http.StatusForbidden {
		t.Fatalf("enregistrement infecte : atteint=%v code=%d", reached, rec.Code)
	}
}

func TestWopiSaveWithoutVerdictIsRefused(t *testing.T) {
	airlockSetup(t, "1")
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	rec, reached, _ := wopiCall(t, "POST", "/contents", grantFor(t, tok), "contenu")
	if reached || rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("sans verdict : atteint=%v code=%d", reached, rec.Code)
	}
}

func TestWopiReadDoesNotGoThroughAirlock(t *testing.T) {
	airlockSetup(t, "1") // aucun scanner : une lecture passée au sas expirerait
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	for _, suffix := range []string{"", "/contents"} {
		if rec, reached, _ := wopiCall(t, "GET", suffix, grantFor(t, tok), ""); !reached {
			t.Fatalf("lecture %q : non atteinte, code=%d", suffix, rec.Code)
		}
	}
}

func TestWopiRefusesMissingOrUnreadableToken(t *testing.T) {
	setup()
	for _, tok := range []string{"", "pas-un-jeton"} {
		if rec, reached, _ := wopiCall(t, "GET", "", tok, ""); reached || rec.Code != http.StatusUnauthorized {
			t.Fatalf("jeton %q : atteint=%v code=%d", tok, reached, rec.Code)
		}
	}
}

func TestWopiRefusesRevokedSession(t *testing.T) {
	setup()
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now().Add(-time.Minute)).Value
	revoke("example\\jdupont")
	if rec, reached, _ := wopiCall(t, "GET", "/contents", grantFor(t, tok), ""); reached || rec.Code != http.StatusUnauthorized {
		t.Fatalf("session revoquee : atteint=%v code=%d", reached, rec.Code)
	}
}

func TestWopiRefusesSessionBeforeBoot(t *testing.T) {
	setup()
	tok := cookieFor(t, "EXAMPLE\\jdupont", boot.Add(-time.Minute)).Value
	if rec, reached, _ := wopiCall(t, "GET", "", grantFor(t, tok), ""); reached || rec.Code != http.StatusUnauthorized {
		t.Fatalf("session avant demarrage : atteint=%v code=%d", reached, rec.Code)
	}
}

// L'access_token n'est jamais renouvele : une edition longue doit pouvoir enregistrer.
func TestWopiIgnoresIdleTimeout(t *testing.T) {
	setup()
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now().Add(-idleCap-10*time.Minute)).Value
	if rec, reached, _ := wopiCall(t, "GET", "/contents", grantFor(t, tok), ""); !reached {
		t.Fatalf("edition longue : non atteinte, code=%d", rec.Code)
	}
}

func TestWopiIframeFollowsSessionRules(t *testing.T) {
	setup()
	for _, tc := range []struct {
		at   time.Time
		want bool
	}{
		{time.Now().Add(-time.Minute), true},
		{time.Now().Add(-idleCap - time.Minute), false},
	} {
		var reached bool
		var saved string
		req := httptest.NewRequest("GET", WithBase("/api/wopi/iframe")+"?path=%2Fa.docx", nil)
		req.AddCookie(cookieFor(t, "EXAMPLE\\jdupont", tc.at))
		rec := httptest.NewRecorder()
		wopiRouter(&reached, &saved).ServeHTTP(rec, req)
		if reached != tc.want {
			t.Fatalf("iframe a %v : atteint=%v, attendu %v (code %d)", tc.at, reached, tc.want, rec.Code)
		}
	}
}

func TestGuardLeavesOtherRoutesUntouched(t *testing.T) {
	setup()
	var reached bool
	var saved string
	rec := httptest.NewRecorder()
	wopiRouter(&reached, &saved).ServeHTTP(rec, httptest.NewRequest("GET", WithBase("/api/files/ls"), nil))
	if !reached {
		t.Fatalf("route hors WOPI : non atteinte, code=%d", rec.Code)
	}
}

func TestWopiPathDecodesFilestashID(t *testing.T) {
	if got := wopiPath(wopiID("/Service/a b.docx")); got != "/Service/a b.docx" {
		t.Fatalf("wopiPath = %q", got)
	}
	if got := wopiPath("sans-separateur"); got != "" {
		t.Fatalf("identifiant illisible : %q", got)
	}
}

// iframeRouter : garde + page d'iframe imitant IframeContentHandler amont (session écrite
// telle quelle dans le formulaire, WOPISrc dans l'adresse de l'éditeur).
func iframeRouter(withWopiSrc bool) *mux.Router {
	r := mux.NewRouter()
	for _, fn := range Hooks.Get.HttpEndpoint() {
		_ = fn(r)
	}
	r.HandleFunc(WithBase("/api/wopi/iframe"), func(res http.ResponseWriter, req *http.Request) {
		action := "https://office.example.com/hosting/wopi/word/edit?lang=fr"
		if withWopiSrc {
			action += "&WOPISrc=" + url.QueryEscape("http://10.0.0.9:8334"+WithBase("/api/wopi/files/")+wopiID("/Service/budget 2027.xlsx"))
		}
		res.Write([]byte(`<form id="wopi_form" method="POST" target="wopi_frame" action="` + action + `">` +
			`<input type="hidden" name="access_token" value="` + token.From(req) + `" /></form>`))
	}).Methods("GET")
	return r
}

var accessTokenValue = regexp.MustCompile(`name="access_token" value="([^"]*)"`)

func TestWopiIframeReplacesSessionWithDocumentToken(t *testing.T) {
	setup()
	c := cookieFor(t, "EXAMPLE\\jdupont", time.Now().Add(-time.Minute))
	req := httptest.NewRequest("GET", WithBase("/api/wopi/iframe")+"?path=%2Fa.docx", nil)
	req.AddCookie(c)
	rec := httptest.NewRecorder()
	iframeRouter(true).ServeHTTP(rec, req)
	body := rec.Body.String()
	if strings.Contains(body, c.Value) {
		t.Fatalf("la session est sortie dans la page : %s", body)
	}
	m := accessTokenValue.FindStringSubmatch(body)
	if m == nil || m[1] == "" {
		t.Fatalf("jeton absent de la page : %s", body)
	}
	g, ok := lookupGrant(m[1], wopiID("/Service/budget 2027.xlsx"))
	if !ok || g.session != c.Value {
		t.Fatalf("jeton non lie au document ou a la session : ok=%v", ok)
	}
	if rec.Header().Get("Content-Length") != strconv.Itoa(len(body)) {
		t.Fatalf("Content-Length %q pour %d octets", rec.Header().Get("Content-Length"), len(body))
	}
}

func TestWopiIframeWithoutWopiSrcNeverLeaksSession(t *testing.T) {
	setup()
	c := cookieFor(t, "EXAMPLE\\jdupont", time.Now().Add(-time.Minute))
	req := httptest.NewRequest("GET", WithBase("/api/wopi/iframe")+"?path=%2Fa.docx", nil)
	req.AddCookie(c)
	rec := httptest.NewRecorder()
	iframeRouter(false).ServeHTTP(rec, req)
	if strings.Contains(rec.Body.String(), c.Value) || rec.Code == http.StatusOK {
		t.Fatalf("sans WOPISrc : code=%d, session dans la page=%v", rec.Code, strings.Contains(rec.Body.String(), c.Value))
	}
}

func TestWopiRefusesRawSessionAsAccessToken(t *testing.T) {
	setup()
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	if rec, reached, _ := wopiCall(t, "GET", "/contents", tok, ""); reached || rec.Code != http.StatusUnauthorized {
		t.Fatalf("session brute : atteint=%v code=%d", reached, rec.Code)
	}
}

func TestWopiGrantIsBoundToItsDocument(t *testing.T) {
	setup()
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	other, err := mintGrant(tok, wopiID("/Service/autre.docx"))
	if err != nil {
		t.Fatal(err)
	}
	if rec, reached, _ := wopiCall(t, "GET", "/contents", other, ""); reached || rec.Code != http.StatusUnauthorized {
		t.Fatalf("jeton d'un autre document : atteint=%v code=%d", reached, rec.Code)
	}
}

func TestWopiGrantExpires(t *testing.T) {
	setup()
	old := wopiGrantTTL
	wopiGrantTTL = -time.Second
	defer func() { wopiGrantTTL = old }()
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	if rec, reached, _ := wopiCall(t, "GET", "", grantFor(t, tok), ""); reached || rec.Code != http.StatusUnauthorized {
		t.Fatalf("jeton expire : atteint=%v code=%d", reached, rec.Code)
	}
}

// Le handler amont lit la session dans access_token : la garde la lui rend côté serveur.
func TestWopiHandlerReceivesSessionServerSide(t *testing.T) {
	setup()
	tok := cookieFor(t, "EXAMPLE\\jdupont", time.Now()).Value
	grant := grantFor(t, tok)
	r := mux.NewRouter()
	for _, fn := range Hooks.Get.HttpEndpoint() {
		_ = fn(r)
	}
	var got string
	r.HandleFunc(WithBase("/api/wopi/files/{path64}"), func(res http.ResponseWriter, req *http.Request) {
		got = req.URL.Query().Get("access_token")
	}).Methods("GET")
	u := WithBase("/api/wopi/files/") + wopiID("/Service/budget 2027.xlsx") + "?access_token=" + url.QueryEscape(grant)
	r.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", u, nil))
	if got != tok {
		t.Fatalf("access_token vu par le handler = %q", got)
	}
}
