/**
 * Controleur principal du panneau Secure File Transfer.
 *
 * Pas d'authentification a gerer (implicite via session Guacamole).
 * Gere : liste des fichiers, upload (staging), download (drive), suppression,
 * et un polling periodique pour rafraichir les statuts (PENDING -> CLEAN une
 * fois le scan antivirus termine).
 */
angular.module('index').controller('filetransferController', [
    '$scope', '$timeout', 'filetransferService',
    function filetransferController($scope, $timeout, filetransferService) {

        // ─────────────────────────────────────────
        // Etat du panneau
        // ─────────────────────────────────────────

        $scope.files = [];
        $scope.loading = false;
        $scope.panelVisible = false;
        $scope.uploading = false;
        $scope.uploadProgress = 0;
        $scope.uploadFileName = '';
        $scope.deleteDialogVisible = false;
        $scope.deleteFileName = null;
        $scope.errorMessage = null;

        var pollPromise = null;

        // ─────────────────────────────────────────
        // Navigation
        // ─────────────────────────────────────────

        $scope.togglePanel = function togglePanel() {
            $scope.panelVisible = !$scope.panelVisible;
            if ($scope.panelVisible) {
                $scope.refresh();
                startPolling();
            } else {
                stopPolling();
            }
        };

        // ─────────────────────────────────────────
        // Chargement des donnees
        // ─────────────────────────────────────────

        $scope.refresh = function refresh() {
            $scope.loading = true;
            $scope.errorMessage = null;

            filetransferService.listFiles()
                .then(function(files) {
                    $scope.files = files || [];
                })
                .catch(function() {
                    $scope.errorMessage = 'FILETRANSFER.ERROR_LOAD';
                })
                .finally(function() {
                    $scope.loading = false;
                });
        };

        /**
         * Rafraichissement silencieux (pour le polling, sans spinner).
         */
        function silentRefresh() {
            return filetransferService.listFiles()
                .then(function(files) {
                    $scope.files = files || [];
                })
                .catch(function() {
                    // silencieux
                });
        }

        // Polling ADAPTATIF : rapide (2s) tant qu'un fichier est "scan en cours"
        // (PENDING) -> rend visible la transition "bloque -> libere" meme si le
        // scan est quasi instantane ; lent (6s) sinon. $timeout auto-replanifie.
        var polling = false;
        function pollTick() {
            silentRefresh().finally(function() {
                if (!polling) return;
                var delay = $scope.hasPending() ? 2000 : 6000;
                pollPromise = $timeout(pollTick, delay);
            });
        }

        function startPolling() {
            if (polling) return;
            polling = true;
            pollPromise = $timeout(pollTick, 2000);
        }

        function stopPolling() {
            polling = false;
            if (pollPromise) {
                $timeout.cancel(pollPromise);
                pollPromise = null;
            }
        }

        // ─────────────────────────────────────────
        // Upload
        // ─────────────────────────────────────────

        $scope.triggerFileInput = function triggerFileInput() {
            document.getElementById('filetransfer-file-input').click();
        };

        $scope.onFileSelected = function onFileSelected(files) {
            uploadList(files);
        };

        $scope.onFileDrop = function onFileDrop(files) {
            uploadList(files);
        };

        function uploadList(files) {
            if (!files || files.length === 0) return;

            var uploadNext = function(index) {
                if (index >= files.length) {
                    $scope.$applyAsync(function() {
                        $scope.uploading = false;
                        $scope.uploadProgress = 0;
                        $scope.uploadFileName = '';
                        silentRefresh();
                    });
                    return;
                }

                var file = files[index];
                $scope.uploading = true;
                $scope.uploadProgress = 0;
                $scope.uploadFileName = file.name;

                filetransferService.uploadFile(file, function(percent) {
                    $scope.$applyAsync(function() {
                        $scope.uploadProgress = percent;
                    });
                })
                .then(function() {
                    // "Scan en cours" IMMEDIAT (avant meme que le scanner tourne)
                    // pour que le blocage soit visible, puis le polling rapide
                    // reconcilie vers CLEAN (libere) ou INFECTED (quarantaine).
                    $scope.$applyAsync(function() {
                        addOptimisticPending(file.name, file.size);
                        startPolling();
                    });
                    uploadNext(index + 1);
                })
                .catch(function() {
                    $scope.$applyAsync(function() {
                        $scope.errorMessage = 'FILETRANSFER.UPLOAD_ERROR';
                    });
                    uploadNext(index + 1);
                });
            };

            uploadNext(0);
        }

        // ─────────────────────────────────────────
        // Download (seulement les fichiers CLEAN)
        // ─────────────────────────────────────────

        $scope.downloadFile = function downloadFile(f) {
            if (f.status !== 'CLEAN') return;
            filetransferService.downloadFile(f.name);
        };

        $scope.isDownloadable = function isDownloadable(f) {
            return f.status === 'CLEAN';
        };

        // ─────────────────────────────────────────
        // Suppression
        // ─────────────────────────────────────────

        $scope.confirmDelete = function confirmDelete(f) {
            $scope.deleteFileName = f.name;
            $scope.deleteDialogVisible = true;
        };

        $scope.cancelDelete = function cancelDelete() {
            $scope.deleteDialogVisible = false;
            $scope.deleteFileName = null;
        };

        $scope.executeDelete = function executeDelete() {
            if (!$scope.deleteFileName) return;

            $scope.loading = true;

            filetransferService.deleteFile($scope.deleteFileName)
                .then(function() {
                    $scope.refresh();
                })
                .catch(function() {
                    $scope.errorMessage = 'FILETRANSFER.DELETE_ERROR';
                })
                .finally(function() {
                    $scope.loading = false;
                    $scope.cancelDelete();
                });
        };

        // ─────────────────────────────────────────
        // Utilitaires
        // ─────────────────────────────────────────

        $scope.formatSize = function formatSize(bytes) {
            return filetransferService.formatFileSize(bytes);
        };

        // Ajoute (ou repasse en) "scan en cours" un fichier juste uploade,
        // sans attendre le prochain poll. Dedup par nom.
        function addOptimisticPending(name, size) {
            for (var i = 0; i < $scope.files.length; i++) {
                if ($scope.files[i].name === name) {
                    $scope.files[i].status = 'PENDING';
                    return;
                }
            }
            $scope.files.push({
                name: name,
                size: size || 0,
                status: 'PENDING',
                mtime: Date.now()
            });
        }

        // Etat agrege (pour le polling adaptatif et l'affichage conditionnel).
        $scope.hasPending = function hasPending() {
            return $scope.files.some(function(f) { return f.status === 'PENDING'; });
        };
        $scope.hasInfected = function hasInfected() {
            return $scope.files.some(function(f) { return f.status === 'INFECTED'; });
        };
        $scope.infectedCount = function infectedCount() {
            return $scope.files.filter(function(f) { return f.status === 'INFECTED'; }).length;
        };

        // Un fichier infecte (quarantaine) n'est ni telechargeable ni supprimable
        // cote utilisateur : c'est un simple avertissement.
        $scope.isDeletable = function isDeletable(f) {
            return f.status !== 'INFECTED';
        };

        /**
         * Badge de statut affiche dans la liste.
         */
        $scope.statusBadge = function statusBadge(status) {
            switch (status) {
                case 'CLEAN':    return '✅'; // ✅
                case 'PENDING':  return '⏳'; // ⏳
                case 'INFECTED': return '⛔'; // ⛔
                default:         return '❓'; // ❓ (GONE/unknown)
            }
        };

        // Nettoyage du polling a la destruction du scope.
        $scope.$on('$destroy', stopPolling);
    }
]);
