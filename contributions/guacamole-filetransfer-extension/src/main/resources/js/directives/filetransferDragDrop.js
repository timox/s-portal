/**
 * Directive drag & drop pour l'upload de fichiers.
 * Permet de deposer des fichiers directement dans la zone de drop.
 */
angular.module('index').directive('filetransferDragDrop', [function filetransferDragDrop() {
    return {
        restrict: 'A',
        scope: {
            onDrop: '&filetransferDragDrop'
        },
        link: function(scope, element) {

            var dropZone = element[0];
            var dragCounter = 0;

            dropZone.addEventListener('dragenter', function(e) {
                e.preventDefault();
                e.stopPropagation();
                dragCounter++;
                dropZone.classList.add('filetransfer-drag-over');
            });

            dropZone.addEventListener('dragleave', function(e) {
                e.preventDefault();
                e.stopPropagation();
                dragCounter--;
                if (dragCounter === 0) {
                    dropZone.classList.remove('filetransfer-drag-over');
                }
            });

            dropZone.addEventListener('dragover', function(e) {
                e.preventDefault();
                e.stopPropagation();
            });

            dropZone.addEventListener('drop', function(e) {
                e.preventDefault();
                e.stopPropagation();
                dragCounter = 0;
                dropZone.classList.remove('filetransfer-drag-over');

                var files = e.dataTransfer.files;
                if (files && files.length > 0) {
                    scope.$apply(function() {
                        scope.onDrop({ files: files });
                    });
                }
            });
        }
    };
}]);
