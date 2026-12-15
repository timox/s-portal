/**
 * Directive principale du panneau Secure File Transfer.
 * Affiche la liste des fichiers (avec badge de statut), la zone d'upload
 * drag & drop, et les dialogues de suppression.
 *
 * Pas d'ecran de connexion (auth implicite via session Guacamole), contrairement
 * a l'extension LinShare.
 */
angular.module('index').directive('filetransferPanel', [function filetransferPanel() {
    return {
        restrict: 'E',
        replace: true,
        template:
            '<div class="filetransfer-panel" ng-class="{\'filetransfer-panel-visible\': panelVisible}">' +
            '  <div class="filetransfer-panel-header">' +
            '    <h3 class="filetransfer-panel-title">{{ \'FILETRANSFER.TITLE\' | translate }}</h3>' +
            '    <button class="filetransfer-btn filetransfer-btn-close" ng-click="togglePanel()">&times;</button>' +
            '  </div>' +

            '  <div class="filetransfer-panel-content" filetransfer-drag-drop="onFileDrop(files)">' +

            // Erreur
            '    <div class="filetransfer-error" ng-if="errorMessage">{{ errorMessage | translate }}</div>' +

            // Barre de progression upload
            '    <div class="filetransfer-upload-progress" ng-if="uploading">' +
            '      <div class="filetransfer-upload-info">' +
            '        <span class="filetransfer-upload-filename">{{ uploadFileName }}</span>' +
            '        <span class="filetransfer-upload-percent">{{ uploadProgress }}%</span>' +
            '      </div>' +
            '      <div class="filetransfer-progress-bar">' +
            '        <div class="filetransfer-progress-fill" ng-style="{\'width\': uploadProgress + \'%\'}"></div>' +
            '      </div>' +
            '    </div>' +

            // Zone d'upload
            '    <div class="filetransfer-upload-zone">' +
            '      <input type="file" id="filetransfer-file-input" multiple style="display:none" onchange="angular.element(this).scope().onFileSelected(this.files)">' +
            '      <button class="filetransfer-btn filetransfer-btn-upload" ng-click="triggerFileInput()">{{ \'FILETRANSFER.UPLOAD_BUTTON\' | translate }}</button>' +
            '      <span class="filetransfer-upload-hint">{{ \'FILETRANSFER.DROP_HINT\' | translate }}</span>' +
            '    </div>' +

            // Toolbar
            '    <div class="filetransfer-toolbar-actions">' +
            '      <button class="filetransfer-btn filetransfer-btn-refresh" ng-click="refresh()" ng-disabled="loading">&#8635; {{ \'FILETRANSFER.REFRESH\' | translate }}</button>' +
            '    </div>' +

            // Chargement
            '    <div class="filetransfer-loading" ng-if="loading"><div class="filetransfer-spinner"></div><span>{{ \'FILETRANSFER.LOADING\' | translate }}</span></div>' +

            // Liste vide
            '    <div class="filetransfer-empty" ng-if="!loading && files.length === 0">{{ \'FILETRANSFER.NO_FILES\' | translate }}</div>' +

            // Liste des fichiers
            '    <div class="filetransfer-file-list" ng-if="!loading">' +
            '      <div class="filetransfer-file-item" ng-repeat="f in files track by f.name">' +
            '        <div class="filetransfer-file-status" title="{{ (\'FILETRANSFER.STATUS_\' + f.status) | translate }}">{{ statusBadge(f.status) }}</div>' +
            '        <div class="filetransfer-file-info">' +
            '          <div class="filetransfer-file-name" title="{{f.name}}">{{f.name}}</div>' +
            '          <div class="filetransfer-file-meta">' +
            '            <span class="filetransfer-file-size">{{formatSize(f.size)}}</span>' +
            '            <span class="filetransfer-file-date">{{f.mtime | date:\'dd/MM/yyyy HH:mm\'}}</span>' +
            '          </div>' +
            '        </div>' +
            '        <div class="filetransfer-file-actions">' +
            '          <button class="filetransfer-btn filetransfer-btn-download" ng-click="downloadFile(f)" ng-disabled="!isDownloadable(f)" title="{{ \'FILETRANSFER.ACTION_DOWNLOAD\' | translate }}">&#11015;</button>' +
            '          <button class="filetransfer-btn filetransfer-btn-delete" ng-click="confirmDelete(f)" title="{{ \'FILETRANSFER.ACTION_DELETE\' | translate }}">&#128465;</button>' +
            '        </div>' +
            '      </div>' +
            '    </div>' +
            '  </div>' +

            // Dialogue de suppression
            '  <div class="filetransfer-dialog-overlay" ng-if="deleteDialogVisible">' +
            '    <div class="filetransfer-dialog">' +
            '      <h4>{{ \'FILETRANSFER.DELETE_TITLE\' | translate }}</h4>' +
            '      <p>{{ \'FILETRANSFER.DELETE_CONFIRM\' | translate }}</p>' +
            '      <div class="filetransfer-dialog-actions">' +
            '        <button class="filetransfer-btn filetransfer-btn-cancel" ng-click="cancelDelete()">{{ \'FILETRANSFER.CANCEL\' | translate }}</button>' +
            '        <button class="filetransfer-btn filetransfer-btn-danger" ng-click="executeDelete()">{{ \'FILETRANSFER.DELETE_BUTTON\' | translate }}</button>' +
            '      </div>' +
            '    </div>' +
            '  </div>' +
            '</div>',
        controller: 'filetransferController'
    };
}]);

/**
 * Injection automatique du panneau Secure File Transfer et du bouton flottant.
 *
 * Mecanisme IDENTIQUE a l'extension LinShare : un bloc .run() differe par
 * $timeout(fn, 0) (apres le digest de bootstrap Angular) cree l'element
 * <filetransfer-panel>, l'ajoute au body, le compile avec un nouveau scope,
 * puis cree le bouton flottant APRES le compile (sinon il serait absorbe par
 * le replace:true de la directive).
 */
angular.module('index').run(['$rootScope', '$compile', '$timeout',
    function($rootScope, $compile, $timeout) {

        // $timeout(fn, 0) execute apres le digest cycle du bootstrap Angular.
        $timeout(function() {

            // 1. Creer et compiler le panneau
            var panel = document.createElement('filetransfer-panel');
            document.body.appendChild(panel);

            var scope = $rootScope.$new();
            $compile(panel)(scope);

            // 2. Creer le bouton flottant APRES le compile
            //    (pour eviter qu'il soit absorbe par le replace:true de la directive)
            var btn = document.createElement('div');
            btn.id = 'filetransfer-floating-btn';
            btn.className = 'filetransfer-floating-btn';
            btn.textContent = '📤'; // outbox tray emoji
            btn.title = 'Secure File Transfer';
            document.body.appendChild(btn);

            btn.addEventListener('click', function() {
                scope.$applyAsync(function() {
                    scope.togglePanel();
                });
            });

            scope.$watch('panelVisible', function(visible) {
                if (visible) {
                    btn.classList.add('filetransfer-floating-btn-active');
                } else {
                    btn.classList.remove('filetransfer-floating-btn-active');
                }
            });
        }, 0);
    }
]);
