/* API / Endpoints — Swagger UI sur la spec OpenAPI RÉELLE servie à la racine du
   portail (/openapi.yaml = copie de api-preparation/openapi-global.yaml, publiée
   par pomeguac_config). « Try it out » tape la VRAIE API (même origine, cookie de
   session transmis via requestInterceptor). Plus de tableau mock. */
function ApiReference(props) {
  const { Button } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const base = (window.PortalAPI && window.PortalAPI.base) || '';
  const specUrl = base + '/openapi.yaml';
  const swaggerRef = React.useRef(null);
  const mounted = React.useRef(false);

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  React.useEffect(() => {
    if (mounted.current) return;
    mounted.current = true;
    const ensure = () => new Promise(function (res) {
      if (window.SwaggerUIBundle) return res();
      if (!document.getElementById('swagger-css')) {
        const css = document.createElement('link');
        css.id = 'swagger-css'; css.rel = 'stylesheet';
        css.href = 'https://unpkg.com/swagger-ui-dist@5.17.14/swagger-ui.css';
        document.head.appendChild(css);
      }
      const s = document.createElement('script');
      s.src = 'https://unpkg.com/swagger-ui-dist@5.17.14/swagger-ui-bundle.js';
      s.onload = res; document.body.appendChild(s);
    });
    ensure().then(function () {
      if (swaggerRef.current && window.SwaggerUIBundle) {
        window.SwaggerUIBundle({
          url: specUrl,
          domNode: swaggerRef.current,
          deepLinking: true,
          docExpansion: 'list',
          defaultModelsExpandDepth: 0,
          presets: [window.SwaggerUIBundle.presets.apis],
          // « Try it out » : envoyer le cookie de session (même origine) -> vraie API.
          requestInterceptor: function (req) { req.credentials = 'same-origin'; return req; },
        });
      }
    });
  }, []);

  const download = function () {
    fetch(specUrl).then(function (r) { return r.text(); }).then(function (t) {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([t], { type: 'text/yaml' }));
      a.download = 'openapi.yaml'; a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    });
  };

  const actions = <Button variant="secondary" icon={<I n="download" />} onClick={download}>openapi.yaml</Button>;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'API / Endpoints', subtitle: 'Spécification OpenAPI réelle — Swagger UI (Try it out actif)', actions })}
      <div style={{ flex: 1, overflowY: 'auto', background: '#fff' }} ref={swaggerRef} />
    </div>
  );
}

window.ApiReference = ApiReference;
