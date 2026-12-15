package plg_security_sessionkill

// Ouverture de session par le portail.
//
// Le coeur ouvre la session Filestash a la place de l'utilisateur (la tuile du portail mene
// directement a son dossier, sans formulaire). Le login de Filestash (POST /api/session) est
// refuse quand il vient de l'agent : son Host est 127.0.0.1 et general.host ne l'accepte pas
// (pkg/middleware/http.go, SecureOrigin). Cet endpoint, en boucle locale comme la revocation,
// fait la meme chose depuis l'interieur : il verifie les identifiants aupres du serveur de
// fichiers et rend le jeton de session, que le coeur pose en cookie.
//
// L'appelant ne choisit ni le serveur ni le partage : il donne le LABEL d'une connexion de la
// configuration (host, share, domain y sont figes) et seulement identifiant, mot de passe et
// chemin. Le mot de passe n'est jamais journalise.

import (
	"encoding/json"
	"net/http"
	"strings"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
	"github.com/mickael-kerjean/filestash/server/pkg/env"
	"github.com/mickael-kerjean/filestash/server/pkg/files"
)

// connections : variable pour les tests.
var connections = func() []map[string]any { return Config.Connections() }

func connectionByLabel(label string) map[string]string {
	for _, c := range connections() {
		if l, _ := c["label"].(string); l == label && label != "" {
			s := MapStringInterfaceToMapStringString(c)
			delete(s, "label")
			return s
		}
	}
	return nil
}

// redact : texte d'une erreur sans le mot de passe, au cas ou le backend le reprendrait.
func redact(err error, password string) string {
	return strings.ReplaceAll(err.Error(), password, "***")
}

func handleOpen(res http.ResponseWriter, req *http.Request) {
	if !fromLoopback(req) {
		SendErrorResult(res, ErrNotAllowed)
		return
	}
	var body struct {
		Connection string `json:"connection"`
		Username   string `json:"username"`
		Password   string `json:"password"`
		Path       string `json:"path"`
	}
	if json.NewDecoder(http.MaxBytesReader(res, req.Body, 4096)).Decode(&body) != nil ||
		strings.TrimSpace(body.Connection) == "" || strings.TrimSpace(body.Username) == "" || body.Password == "" {
		SendErrorResult(res, ErrNotValid)
		return
	}
	session := connectionByLabel(body.Connection)
	if session == nil {
		SendErrorResult(res, ErrNotFound)
		return
	}
	session["username"] = strings.TrimSpace(body.Username)
	session["password"] = body.Password
	// Session enracinee sur le partage : le dossier demande n'est qu'une destination, verifiee ci-dessous,
	// pas la racine de l'utilisateur (il peut remonter, la limite d'acces reste le partage).
	session["path"] = "/"
	session["timestamp"] = time.Now().Format(time.RFC3339)

	// Backend.Get(...).Init et non files.NewBackend : le type vient de la configuration, pas de
	// l'appelant, il n'y a rien a re-verifier.
	backend, err := Backend.Get(session["type"]).Init(session, &App{Context: req.Context()})
	if err != nil {
		Log.Stdout("AUDIT action[open_fail] step[connect] backend[%s] user[%s] err[%s]", session["type"], session["username"], redact(err, body.Password))
		SendErrorResult(res, ErrAuthenticationFailed)
		return
	}
	home, err := files.GetHome(backend, EnforceDirectory(body.Path))
	if err != nil {
		Log.Stdout("AUDIT action[open_fail] step[path] backend[%s] user[%s] path[%s] err[%s]", session["type"], session["username"], EnforceDirectory(body.Path), redact(err, body.Password))
		SendErrorResult(res, ErrAuthenticationFailed)
		return
	}
	plain, err := json.Marshal(session)
	if err != nil {
		SendErrorResult(res, NewError(err.Error(), 500))
		return
	}
	enc, err := EncryptString(env.SECRET_KEY_DERIVATE_FOR_USER, string(plain))
	if err != nil {
		SendErrorResult(res, NewError(err.Error(), 500))
		return
	}
	Log.Stdout("AUDIT action[open] backend[%s] user[%s]", session["type"], session["username"])
	SendSuccessResult(res, map[string]string{"authorization": enc, "home": home})
}
