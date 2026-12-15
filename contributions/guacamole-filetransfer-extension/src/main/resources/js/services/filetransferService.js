/**
 * Service d'acces a la ressource REST Secure File Transfer.
 *
 * La ressource est exposee par Guacamole sous :
 *   /api/session/ext/filetransfer/*
 * (montee via FileTransferUserContext.getResource(), scope a l'utilisateur
 * authentifie courant).
 *
 * Contrairement a l'extension LinShare, il n'y a AUCUNE auth OIDC autonome :
 * l'authentification est implicite (session Guacamole). Le token de session
 * Guacamole est obtenu via authenticationService.getCurrentToken() et passe
 * en query param ?token=... sur chaque requete (convention REST Guacamole).
 */
angular.module('index').factory('filetransferService', ['$http', '$q', 'authenticationService',
    function filetransferService($http, $q, authenticationService) {

        var API_BASE = 'api/session/ext/filetransfer';

        var service = {};

        /**
         * Construit une URL avec le token de session Guacamole en query param.
         * @param {string} path - Chemin relatif (commence par /)
         * @returns {string} URL complete avec ?token=...
         */
        function url(path) {
            var token = authenticationService.getCurrentToken();
            var sep = (path.indexOf('?') >= 0) ? '&' : '?';
            return API_BASE + path + sep + 'token=' + encodeURIComponent(token || '');
        }

        // -------------------------------------------
        // Liste des fichiers
        // -------------------------------------------

        /**
         * Liste les fichiers de l'utilisateur (staging PENDING + drive CLEAN).
         * @returns {Promise<Array>} Liste des fichiers {name, size, status, mtime}
         */
        service.listFiles = function listFiles() {
            return $http.get(url('/files'))
                .then(function(response) {
                    return response.data;
                });
        };

        /**
         * Recupere le statut d'un fichier.
         * @param {string} name - Nom (relatif) du fichier
         * @returns {Promise<Object>} {name, status}
         */
        service.getStatus = function getStatus(name) {
            return $http.get(url('/files/' + encodeURIComponent(name) + '/status'))
                .then(function(response) {
                    return response.data;
                });
        };

        // -------------------------------------------
        // Upload (vers staging)
        // -------------------------------------------

        /**
         * Upload un fichier vers le staging (scanne par antivirus avant
         * d'apparaitre comme CLEAN dans le drive).
         * @param {File} file - Fichier a uploader
         * @param {Function} [onProgress] - Callback de progression (0-100)
         * @returns {Promise<Object>} {name, status}
         */
        service.uploadFile = function uploadFile(file, onProgress) {
            var deferred = $q.defer();

            var xhr = new XMLHttpRequest();
            xhr.open('POST', url('/upload'), true);

            // Encode le nom en ASCII safe (les headers HTTP n'acceptent pas Unicode > 255)
            xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
            xhr.setRequestHeader('Content-Type', 'application/octet-stream');

            xhr.upload.addEventListener('progress', function(e) {
                if (e.lengthComputable && onProgress) {
                    var percent = Math.round((e.loaded / e.total) * 100);
                    onProgress(percent);
                }
            });

            xhr.addEventListener('load', function() {
                if (xhr.status >= 200 && xhr.status < 300) {
                    try {
                        deferred.resolve(JSON.parse(xhr.responseText));
                    } catch (e) {
                        deferred.resolve(xhr.responseText);
                    }
                } else {
                    deferred.reject({
                        status: xhr.status,
                        message: xhr.responseText
                    });
                }
            });

            xhr.addEventListener('error', function() {
                deferred.reject({ message: 'Erreur reseau lors de l\'upload' });
            });

            xhr.send(file);
            return deferred.promise;
        };

        // -------------------------------------------
        // Download (depuis drive uniquement)
        // -------------------------------------------

        /**
         * Telecharge un fichier depuis le drive (fichiers scannes clean).
         * @param {string} name - Nom (relatif) du fichier
         */
        service.downloadFile = function downloadFile(name) {
            triggerDownload(url('/files/' + encodeURIComponent(name) + '/download'), name);
        };

        // -------------------------------------------
        // Suppression
        // -------------------------------------------

        /**
         * Supprime un fichier (staging et/ou drive).
         * @param {string} name - Nom (relatif) du fichier
         * @returns {Promise}
         */
        service.deleteFile = function deleteFile(name) {
            return $http.delete(url('/files/' + encodeURIComponent(name)))
                .then(function(response) {
                    return response.data;
                });
        };

        // -------------------------------------------
        // Utilitaires
        // -------------------------------------------

        /**
         * Declenche un telechargement dans le navigateur via XHR + Blob
         * (pour traiter proprement les 404 et inclure le token).
         */
        function triggerDownload(downloadUrl, fileName) {
            var xhr = new XMLHttpRequest();
            xhr.open('GET', downloadUrl, true);
            xhr.responseType = 'blob';

            xhr.addEventListener('load', function() {
                if (xhr.status >= 200 && xhr.status < 300) {
                    var blob = xhr.response;
                    var blobUrl = URL.createObjectURL(blob);
                    var a = document.createElement('a');
                    a.href = blobUrl;
                    a.download = (fileName || 'download').split('/').pop();
                    a.style.display = 'none';
                    document.body.appendChild(a);
                    a.click();
                    document.body.removeChild(a);
                    setTimeout(function() { URL.revokeObjectURL(blobUrl); }, 1000);
                }
            });

            xhr.send();
        }

        /**
         * Formate une taille de fichier en unite lisible.
         * @param {number} bytes - Taille en octets
         * @returns {string} Taille formatee
         */
        service.formatFileSize = function formatFileSize(bytes) {
            if (!bytes) return '0 o';
            var units = ['o', 'Ko', 'Mo', 'Go', 'To'];
            var i = Math.floor(Math.log(bytes) / Math.log(1024));
            return (bytes / Math.pow(1024, i)).toFixed(1) + ' ' + units[i];
        };

        return service;
    }
]);
