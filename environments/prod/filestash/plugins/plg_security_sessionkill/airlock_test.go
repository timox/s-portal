package plg_security_sessionkill

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	. "github.com/mickael-kerjean/filestash/server/common"
)

type airlockDirs struct{ staging, clean, quarantine string }

func airlockSetup(t *testing.T, timeoutSeconds string) airlockDirs {
	t.Helper()
	setup()
	root := t.TempDir()
	d := airlockDirs{filepath.Join(root, "staging"), filepath.Join(root, "clean"), filepath.Join(root, "quarantine")}
	t.Setenv("AIRLOCK_STAGING", d.staging)
	t.Setenv("AIRLOCK_CLEAN", d.clean)
	t.Setenv("AIRLOCK_QUARANTINE", d.quarantine)
	t.Setenv("AIRLOCK_MAX_BYTES", "1024")
	t.Setenv("AIRLOCK_TIMEOUT_SECONDS", timeoutSeconds)
	return d
}

// fakeScanner imite scan-airlock.sh : prend ce qui arrive en staging, rend le verdict demandé.
func fakeScanner(d airlockDirs, verdict string) {
	go func() {
		for i := 0; i < 100; i++ {
			files, _ := filepath.Glob(filepath.Join(d.staging, "*", "*"))
			for _, f := range files {
				user := filepath.Base(filepath.Dir(f))
				name := filepath.Base(f)
				switch verdict {
				case "CLEAN":
					_ = os.MkdirAll(filepath.Join(d.clean, user), 0o755)
					_ = os.Rename(f, filepath.Join(d.clean, user, name))
				case "INFECTED":
					_ = os.MkdirAll(filepath.Join(d.quarantine, user), 0o755)
					_ = os.Rename(f, filepath.Join(d.quarantine, user, name+".20261027T090000Z"))
				}
				return
			}
			time.Sleep(20 * time.Millisecond)
		}
	}()
}

func upload(t *testing.T, body string, headers map[string]string) (rec *httptest.ResponseRecorder, saved string, reached bool) {
	t.Helper()
	var mw func(HandlerFunc) HandlerFunc
	for _, m := range Hooks.Get.Middleware() {
		mw = m
	}
	h := mw(func(_ *App, _ http.ResponseWriter, r *http.Request) {
		reached = true
		b, _ := io.ReadAll(r.Body)
		saved = string(b)
	})
	req := httptest.NewRequest("POST", WithBase("/api/files/save")+"?path=%2FService%2Frapport%20final.pdf", strings.NewReader(body))
	req.AddCookie(cookieFor(t, "EXAMPLE\\jdupont", time.Now().Add(-time.Minute)))
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	rec = httptest.NewRecorder()
	h(&App{}, rec, req)
	return rec, saved, reached
}

func TestCleanUploadReachesBackendWithOriginalContent(t *testing.T) {
	d := airlockSetup(t, "5")
	fakeScanner(d, "CLEAN")
	rec, saved, reached := upload(t, "contenu du fichier", nil)
	if !reached || saved != "contenu du fichier" {
		t.Fatalf("fichier propre : atteint=%v contenu=%q code=%d", reached, saved, rec.Code)
	}
	// Rien ne reste au sas une fois l'envoi traité.
	left, _ := filepath.Glob(filepath.Join(d.clean, "*", "*"))
	if len(left) != 0 {
		t.Fatalf("fichier propre non nettoyé : %v", left)
	}
}

func TestInfectedUploadIsRefusedAndNotWritten(t *testing.T) {
	d := airlockSetup(t, "5")
	fakeScanner(d, "INFECTED")
	rec, _, reached := upload(t, "X5O!P%@AP", nil)
	if reached || rec.Code != http.StatusForbidden || !strings.Contains(rec.Body.String(), "infecté") {
		t.Fatalf("fichier infecté : atteint=%v code=%d corps=%s", reached, rec.Code, rec.Body.String())
	}
}

func TestNoVerdictInTimeIsRefusedAndStagedFileRemoved(t *testing.T) {
	d := airlockSetup(t, "1") // aucun scanner : pas de verdict
	rec, _, reached := upload(t, "contenu", nil)
	if reached || rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("sans verdict : atteint=%v code=%d, attendu refus 503", reached, rec.Code)
	}
	left, _ := filepath.Glob(filepath.Join(d.staging, "*", "*"))
	if len(left) != 0 {
		t.Fatalf("fichier laissé au sas sans verdict : %v", left)
	}
}

func TestTooLargeIsRefusedBeforeStaging(t *testing.T) {
	d := airlockSetup(t, "5")
	rec, _, reached := upload(t, strings.Repeat("a", 2048), nil)
	if reached || rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("trop gros : atteint=%v code=%d, attendu 413", reached, rec.Code)
	}
	if files, _ := filepath.Glob(filepath.Join(d.staging, "*", "*")); len(files) != 0 {
		t.Fatalf("un fichier trop gros ne doit pas entrer au sas : %v", files)
	}
}

type countingReader struct {
	r io.Reader
	n int64
}

func (c *countingReader) Read(p []byte) (int, error) {
	n, err := c.r.Read(p)
	c.n += int64(n)
	return n, err
}
func (c *countingReader) Close() error { return nil }

// Un refus de taille ne repond qu'apres avoir lu tout le corps : sinon le navigateur, qui envoie encore,
// voit la connexion coupee et affiche une erreur sans message.
func TestTooLargeBodyIsDrainedBeforeReplying(t *testing.T) {
	airlockSetup(t, "5")
	var mw func(HandlerFunc) HandlerFunc
	for _, m := range Hooks.Get.Middleware() {
		mw = m
	}
	h := mw(func(_ *App, _ http.ResponseWriter, _ *http.Request) { t.Fatal("ne doit pas atteindre le backend") })
	body := &countingReader{r: strings.NewReader(strings.Repeat("a", 5000))}
	req := httptest.NewRequest("POST", WithBase("/api/files/save")+"?path=%2Fa.bin", body)
	req.ContentLength = 5000
	req.AddCookie(cookieFor(t, "jdupont", time.Now().Add(-time.Minute)))
	rec := httptest.NewRecorder()
	h(&App{}, rec, req)
	if rec.Code != http.StatusRequestEntityTooLarge || body.n != 5000 {
		t.Fatalf("code=%d lu=%d/5000, attendu 413 apres lecture complete", rec.Code, body.n)
	}
}

func TestChunkedOrDeltaProtocolsAreRefused(t *testing.T) {
	airlockSetup(t, "5")
	for _, h := range []map[string]string{
		{"Tus-Resumable": "1.0.0"},
		{"Content-Type": "application/vnd.filestash.delta.rdiff"},
	} {
		if rec, _, reached := upload(t, "x", h); reached || rec.Code != http.StatusNotImplemented {
			t.Fatalf("%v : atteint=%v code=%d, attendu 501", h, reached, rec.Code)
		}
	}
}

func TestStagedNameKeepsNoPathAndIsUnique(t *testing.T) {
	a, _ := stagedName("/Service/../../etc/passwd")
	b, _ := stagedName("/Service/../../etc/passwd")
	if strings.ContainsAny(a, "/\\") || a == b {
		t.Fatalf("nom de sas : %q %q", a, b)
	}
	if userDir("EXAMPLE\\jdupont") != "example_jdupont" || userDir("..") != "" {
		t.Fatalf("dossier utilisateur : %q %q", userDir("EXAMPLE\\jdupont"), userDir(".."))
	}
}

func TestAirlockAbsentLeavesUploadsUntouched(t *testing.T) {
	setup()
	t.Setenv("AIRLOCK_STAGING", "")
	if _, reached := call("POST", WithBase("/api/files/save"), cookieFor(t, "jdupont", time.Now().Add(-time.Minute))); !reached {
		t.Fatal("sans sas configuré, l'envoi passe comme avant")
	}
}
