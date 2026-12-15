package plg_security_sessionkill

import (
	_ "embed"

	. "github.com/mickael-kerjean/filestash/server/common"
)

// Interface d'envoi (public/assets/pages/filespage/ctrl_upload.js) : pendant l'analyse du sas
// antivirus la ligne de l'envoi affiche « Analyse antivirus en cours... », et un refus affiche
// le motif renvoyé par le serveur (« Fichier infecté : envoi refusé ») au lieu de « Error ».
// Correctif au format git diff, appliqué par Filestash à la volée (pkg/frontend/static.go,
// applyPatch). Il est écrit pour la révision figée dans environments/prod/filestash/Dockerfile :
// à revoir à chaque changement de FILESTASH_REF (le test TestUploadPatchAppliesToUpstream le signale).
//
//go:embed assets/upload_airlock.diff
var uploadPatch []byte

func init() {
	if _, on := airlock(); on {
		Hooks.Register.StaticPatch(uploadPatch)
	}
}
