package plg_security_sessionkill

import (
	"bytes"
	"os"
	"strings"
	"testing"

	"github.com/bluekeyes/go-gitdiff/gitdiff"
)

// Le correctif doit s'appliquer tel quel sur la révision amont figée : sinon Filestash l'ignore
// en silence côté utilisateur (l'interface retombe sur « Error »).
func TestUploadPatchAppliesToUpstream(t *testing.T) {
	const src = "../../../public/assets/pages/filespage/ctrl_upload.js"
	orig, err := os.ReadFile(src)
	if err != nil {
		t.Skip("sources amont absentes : " + err.Error())
	}
	files, _, err := gitdiff.Parse(bytes.NewReader(uploadPatch))
	if err != nil || len(files) != 1 {
		t.Fatalf("correctif illisible : %v (%d fichiers)", err, len(files))
	}
	if strings.TrimPrefix(files[0].NewName, "public") != "/assets/pages/filespage/ctrl_upload.js" || files[0].NewName != files[0].OldName {
		t.Fatalf("nom de fichier inattendu : %q", files[0].NewName)
	}
	var out bytes.Buffer
	if err := gitdiff.Apply(&out, bytes.NewReader(orig), files[0]); err != nil {
		t.Fatalf("le correctif ne s'applique plus : %v", err)
	}
	for _, want := range []string{"Analyse antivirus en cours", "JSON.parse(xhr.responseText).message", "err.message"} {
		if !strings.Contains(out.String(), want) {
			t.Fatalf("%q absent du fichier corrigé", want)
		}
	}
}
