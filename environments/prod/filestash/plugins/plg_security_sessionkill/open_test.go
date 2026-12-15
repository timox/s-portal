package plg_security_sessionkill

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
	"github.com/mickael-kerjean/filestash/server/pkg/env"

	"github.com/gorilla/mux"
)

// fakeBackend : accepte le mot de passe "good", refuse tout autre.
type fakeBackend struct{ IBackend }

func (fakeBackend) Init(p map[string]string, _ *App) (IBackend, error) {
	if p["password"] != "good" {
		return nil, ErrAuthenticationFailed
	}
	return fakeBackend{}, nil
}
func (fakeBackend) LoginForm() Form                  { return Form{} }
func (fakeBackend) Ls(string) ([]os.FileInfo, error) { return nil, nil }

func init() { Backend.Register("fake", fakeBackend{}) }

func openSetup() {
	setup()
	connections = func() []map[string]any {
		return []map[string]any{
			{"type": "fake", "label": "NAS", "host": "nas.example", "share": "portail", "domain": "EXAMPLE"},
		}
	}
}

func openCall(remote, body string) (int, map[string]any) {
	r := mux.NewRouter()
	for _, fn := range Hooks.Get.HttpEndpoint() {
		_ = fn(r)
	}
	req := httptest.NewRequest("POST", WithBase("/api/internal/open"), strings.NewReader(body))
	req.RemoteAddr = remote
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, req)
	var out map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &out)
	return rec.Code, out
}

func TestOpenReturnsSessionToken(t *testing.T) {
	openSetup()
	code, out := openCall("127.0.0.1:40000", `{"connection":"NAS","username":"jdupont","password":"good","path":"/Compta"}`)
	if code != http.StatusOK {
		t.Fatalf("ouverture : code=%d corps=%v", code, out)
	}
	token, _ := out["result"].(map[string]any)["authorization"].(string)
	plain, err := DecryptString(env.SECRET_KEY_DERIVATE_FOR_USER, token)
	if err != nil {
		t.Fatalf("jeton illisible : %v", err)
	}
	var s map[string]string
	_ = json.Unmarshal([]byte(plain), &s)
	// Serveur, partage et domaine viennent de la configuration, jamais de l'appelant.
	if s["type"] != "fake" || s["host"] != "nas.example" || s["share"] != "portail" || s["domain"] != "EXAMPLE" {
		t.Fatalf("champs figes absents du jeton : %v", s)
	}
	if s["username"] != "jdupont" || s["path"] != "/" || s["timestamp"] == "" {
		t.Fatalf("session mal construite : %v", s)
	}
	if _, has := s["label"]; has {
		t.Fatal("le label n'a pas sa place dans la session")
	}
	// La session produite passe le plugin : un cookie frais est accepte.
	c := cookieFor(t, "jdupont", mustParse(t, s["timestamp"]))
	if _, reached := call("GET", "/api/files/ls", c); !reached {
		t.Fatal("une session ouverte par le portail doit passer le middleware")
	}
}

func TestOpenRefusesWrongPasswordUnknownLabelAndBadBody(t *testing.T) {
	openSetup()
	for name, body := range map[string]string{
		"mot de passe faux": `{"connection":"NAS","username":"jdupont","password":"bad"}`,
		"label inconnu":     `{"connection":"AUTRE","username":"jdupont","password":"good"}`,
		"sans mot de passe": `{"connection":"NAS","username":"jdupont"}`,
		"sans identifiant":  `{"connection":"NAS","password":"good"}`,
		"corps invalide":    `pas du json`,
	} {
		if code, _ := openCall("127.0.0.1:40000", body); code == http.StatusOK {
			t.Fatalf("%s : refus attendu", name)
		}
	}
}

func TestOpenOnlyFromLoopback(t *testing.T) {
	openSetup()
	ok := `{"connection":"NAS","username":"jdupont","password":"good"}`
	for name, remote := range map[string]string{"coeur": "10.0.1.85:50000", "VM": "10.0.1.89:50000", "illisible": "n/a"} {
		if code, _ := openCall(remote, ok); code == http.StatusOK {
			t.Fatalf("%s : l'ouverture ne doit etre acceptee que depuis la boucle locale", name)
		}
	}
}

func TestOpenCallerCannotOverridePinnedFields(t *testing.T) {
	openSetup()
	code, out := openCall("127.0.0.1:40000", `{"connection":"NAS","username":"jdupont","password":"good","host":"evil.example","share":"autre","domain":"X","type":"sftp"}`)
	if code != http.StatusOK {
		t.Fatalf("code=%d", code)
	}
	token := out["result"].(map[string]any)["authorization"].(string)
	plain, _ := DecryptString(env.SECRET_KEY_DERIVATE_FOR_USER, token)
	var s map[string]string
	_ = json.Unmarshal([]byte(plain), &s)
	if s["host"] != "nas.example" || s["share"] != "portail" || s["type"] != "fake" || s["domain"] != "EXAMPLE" {
		t.Fatalf("l'appelant a pu modifier un champ fige : %v", s)
	}
}

func mustParse(t *testing.T, ts string) time.Time {
	t.Helper()
	v, err := time.Parse(time.RFC3339, ts)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

func TestRedactHidesThePassword(t *testing.T) {
	if got := redact(ErrNotFound, "x"); strings.Contains(got, "secret") {
		t.Fatal(got)
	}
	if got := redact(NewError("login secret-pw failed", 400), "secret-pw"); strings.Contains(got, "secret-pw") || !strings.Contains(got, "***") {
		t.Fatalf("mot de passe non masque : %s", got)
	}
}
