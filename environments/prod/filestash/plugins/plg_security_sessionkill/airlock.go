// Sas antivirus des envois : même mécanique que le drive Guacamole (scan-airlock.sh).
//
// Un envoi (POST /api/files/save, ou enregistrement WOPI par l'éditeur bureautique, cf. wopi.go) n'est écrit sur le partage qu'après un verdict CLEAN du
// scanner du sas. Le plugin ne scanne pas lui-même :
//
//  1. il écrit le corps dans <staging>/<utilisateur>/<id>-<nom> ;
//  2. le scanner (scan-airlock.sh, image guacamole-drive-scanner) le prend, l'analyse avec
//     clamd, puis le déplace dans <clean>/<utilisateur>/ (CLEAN) ou dans
//     <quarantine>/<utilisateur>/<id>-<nom>.<horodatage> (INFECTED) et journalise le verdict ;
//  3. le plugin attend l'un des deux, puis laisse Filestash écrire le fichier propre sur le
//     partage avec la session de l'utilisateur (les ACL du partage s'appliquent avec son compte).
//
// Aucun repli : sans verdict dans le délai, ou sur toute erreur, l'envoi est refusé. Un
// fichier plus gros que la limite de clamd (StreamMaxLength) est refusé d'emblée.
//
// Actif seulement si AIRLOCK_STAGING, AIRLOCK_CLEAN et AIRLOCK_QUARANTINE sont définis ; le
// déploiement Ansible les pose toujours.
package plg_security_sessionkill

import (
	"crypto/rand"
	"encoding/hex"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
)

const (
	airlockDefaultMax     = 100 * 1024 * 1024 // StreamMaxLength de clamd (valeur du clamd du drive Guacamole)
	airlockDefaultTimeout = 50 * time.Second  // sous le timeout server de HAProxy (60 s)
	airlockPoll           = 200 * time.Millisecond
	// Corps lu et jeté avant de repondre a un refus de taille : repondre sans l'avoir lu fait fermer la
	// connexion pendant que le navigateur envoie encore, il voit une coupure et pas le message.
	airlockDrainMax = 2 << 30
)

var (
	unsafeName = regexp.MustCompile(`[^A-Za-z0-9._ -]`)
	unsafeUser = regexp.MustCompile(`[^a-z0-9._-]`)
)

type airlockConfig struct {
	staging, clean, quarantine string
	max                        int64
	timeout                    time.Duration
}

// airlock lit la configuration à chaque requête (variables d'environnement) ; ok=false : sas absent.
func airlock() (c airlockConfig, ok bool) {
	c = airlockConfig{
		staging:    os.Getenv("AIRLOCK_STAGING"),
		clean:      os.Getenv("AIRLOCK_CLEAN"),
		quarantine: os.Getenv("AIRLOCK_QUARANTINE"),
		max:        airlockDefaultMax,
		timeout:    airlockDefaultTimeout,
	}
	if v, err := strconv.ParseInt(os.Getenv("AIRLOCK_MAX_BYTES"), 10, 64); err == nil && v > 0 {
		c.max = v
	}
	if v, err := strconv.Atoi(os.Getenv("AIRLOCK_TIMEOUT_SECONDS")); err == nil && v > 0 {
		c.timeout = time.Duration(v) * time.Second
	}
	return c, c.staging != "" && c.clean != "" && c.quarantine != ""
}

// isUpload : requête qui dépose un contenu de fichier sur le partage.
func isUpload(req *http.Request) bool {
	return req.URL.Path == WithBase("/api/files/save") &&
		(req.Method == http.MethodPost || req.Method == http.MethodPatch)
}

// userDir : nom de dossier du sas pour une identité (un seul segment, sans séparateur).
func userDir(id string) string {
	return strings.Trim(unsafeUser.ReplaceAllString(strings.ToLower(id), "_"), ".")
}

func stagedName(path string) (string, error) {
	b := make([]byte, 8)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	name := unsafeName.ReplaceAllString(filepath.Base(strings.ReplaceAll(path, "\\", "/")), "_")
	if len(name) > 100 {
		name = name[len(name)-100:]
	}
	return hex.EncodeToString(b) + "-" + strings.TrimLeft(name, "."), nil
}

// verdict attend le résultat du scanner : "CLEAN", "INFECTED", ou "" au délai.
func waitVerdict(c airlockConfig, user, name string) string {
	clean := filepath.Join(c.clean, user, name)
	deadline := time.Now().Add(c.timeout)
	for time.Now().Before(deadline) {
		if _, err := os.Stat(clean); err == nil {
			return "CLEAN"
		}
		if m, _ := filepath.Glob(filepath.Join(c.quarantine, user, name+".*")); len(m) > 0 {
			return "INFECTED"
		}
		time.Sleep(airlockPoll)
	}
	return ""
}

// drain lit et jette le reste du corps (borne airlockDrainMax) pour que le refus soit lisible par le navigateur.
func drain(req *http.Request) {
	_, _ = io.Copy(io.Discard, io.LimitReader(req.Body, airlockDrainMax))
	req.Body.Close()
}

// handleUpload fait passer l'envoi par le sas. deliver n'est appelé qu'avec un fichier propre.
// path : chemin du fichier sur le partage, dont seul le nom sert (nom au sas).
func handleUpload(c airlockConfig, s map[string]string, path string, res http.ResponseWriter, req *http.Request, deliver func(http.ResponseWriter, *http.Request)) {
	if _, tus := req.Header["Tus-Resumable"]; tus || strings.HasPrefix(req.Header.Get("Content-Type"), "application/vnd.filestash.delta.rdiff") {
		// Un envoi par morceaux ou par delta ne contient pas le fichier entier : non analysable.
		Log.Warning("AUDIT action[airlock_refused] reason[protocol] user[%s]", identity(s))
		SendErrorResult(res, NewError("Mode d'envoi non pris en charge par l'analyse antivirus", http.StatusNotImplemented))
		return
	}
	user := userDir(identity(s))
	if user == "" {
		SendErrorResult(res, ErrNotAllowed)
		return
	}
	if req.ContentLength > c.max {
		Log.Warning("AUDIT action[airlock_refused] reason[too_large] user[%s] size[%d]", user, req.ContentLength)
		drain(req)
		SendErrorResult(res, NewError("Fichier trop volumineux pour l'analyse antivirus ("+strconv.FormatInt(c.max>>20, 10)+" Mo maximum)", http.StatusRequestEntityTooLarge))
		return
	}
	name, err := stagedName(path)
	if err != nil {
		SendErrorResult(res, NewError("Dépôt au sas impossible", http.StatusServiceUnavailable))
		return
	}
	dir := filepath.Join(c.staging, user)
	staged := filepath.Join(dir, name)
	if err := os.MkdirAll(dir, 0o770); err != nil {
		Log.Error("AUDIT action[airlock_unavailable] step[mkdir] user[%s] err[%s]", user, err.Error())
		SendErrorResult(res, NewError("Analyse antivirus indisponible : envoi refusé", http.StatusServiceUnavailable))
		return
	}
	f, err := os.OpenFile(staged, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o660)
	if err != nil {
		Log.Error("AUDIT action[airlock_unavailable] step[create] user[%s] err[%s]", user, err.Error())
		SendErrorResult(res, NewError("Analyse antivirus indisponible : envoi refusé", http.StatusServiceUnavailable))
		return
	}
	n, err := io.Copy(f, io.LimitReader(req.Body, c.max+1))
	req.Body.Close()
	f.Close()
	if err != nil || n > c.max {
		os.Remove(staged)
		if err == nil {
			Log.Warning("AUDIT action[airlock_refused] reason[too_large] user[%s] size[>%d]", user, c.max)
			drain(req)
			SendErrorResult(res, NewError("Fichier trop volumineux pour l'analyse antivirus ("+strconv.FormatInt(c.max>>20, 10)+" Mo maximum)", http.StatusRequestEntityTooLarge))
		} else {
			SendErrorResult(res, NewError("Envoi interrompu", http.StatusBadRequest))
		}
		return
	}

	switch waitVerdict(c, user, name) {
	case "CLEAN":
		clean := filepath.Join(c.clean, user, name)
		defer os.Remove(clean)
		cf, err := os.Open(clean)
		if err != nil {
			Log.Error("AUDIT action[airlock_unavailable] step[open_clean] user[%s] err[%s]", user, err.Error())
			SendErrorResult(res, NewError("Analyse antivirus indisponible : envoi refusé", http.StatusServiceUnavailable))
			return
		}
		defer cf.Close()
		req.Body = cf
		req.ContentLength = n
		deliver(res, req)
	case "INFECTED":
		Log.Warning("AUDIT action[airlock_infected] user[%s] file[%s]", user, name)
		SendErrorResult(res, NewError("Fichier infecté : envoi refusé", http.StatusForbidden))
	default:
		// Pas de verdict : le fichier reste au sas jusqu'au prochain passage ; on le retire, rien n'est livré.
		os.Remove(staged)
		Log.Error("AUDIT action[airlock_unavailable] step[timeout] user[%s] file[%s]", user, name)
		SendErrorResult(res, NewError("Analyse antivirus indisponible : envoi refusé", http.StatusServiceUnavailable))
	}
}
