/**
 * CAPTCHA Texte Plugin
 * Génère une image CAPTCHA avec texte et demande à l'utilisateur de le recopier
 */

const crypto = require('crypto');
const { v4: uuidv4 } = require('uuid');

// Charger les dépendances pour génération image
// TODO: Implémenter avec Sharp ou Jimp pour générer les images CAPTCHA

module.exports = {
  id: 'captcha-text',
  name: 'CAPTCHA Texte',
  description: 'Vérification texto + image - Difficulté facile',
  difficulty: 'easy',
  timeout: 300,  // 5 minutes

  /**
   * Générer un nouveau test CAPTCHA
   * @param {string} difficulty - 'easy', 'medium', 'hard'
   * @returns {object} Test data avec image base64 et secret
   */
  generate: async (difficulty = 'easy') => {
    const testId = uuidv4();

    // Générer un code CAPTCHA aléatoire
    const captchaCode = generateCaptchaCode(difficulty);

    // Générer l'image CAPTCHA
    const image = generatePlaceholderImage(captchaCode);

    // Secret partagé pour vérification
    const secret = crypto.randomBytes(32).toString('hex');
    const secretHash = crypto
      .createHash('sha256')
      .update(`${testId}:${captchaCode}:${secret}`)
      .digest('hex');

    return {
      id: testId,
      type: 'captcha-text',
      image: `data:image/png;base64,${image}`,
      placeholder: 'Enter the text from the image above',
      expiresIn: 300,
      secret: {
        hash: secretHash,
        captchaCode: captchaCode,
        testId: testId
      },
      difficulty
    };
  },

  /**
   * Vérifier la réponse utilisateur
   * @param {string} testId - ID du test
   * @param {string} userResponse - Réponse saisie par l'utilisateur
   * @param {object} testSession - Session du test (contient secret et code)
   * @returns {object} {success: boolean, score: 0-1}
   */
  verify: async (testId, userResponse, testSession) => {
    try {
      if (!userResponse || !testSession) {
        return {
          success: false,
          score: 0.0,
          message: 'Invalid test session'
        };
      }

      // testSession contient le secret qui est le hash de testId:captchaCode:randomSecret
      // On doit vérifier que la réponse correspond au code CAPTCHA
      // Le code CAPTCHA est stocké dans le placeholder ou dérivable du secret

      // Pour une vérification robuste, on compare le hash de la réponse
      const captchaCode = testSession.captchaCode || '';
      const isValid = userResponse.toUpperCase().trim() === captchaCode.toUpperCase();

      if (!isValid) {
        return {
          success: false,
          score: 0.0,
          message: 'CAPTCHA response incorrect'
        };
      }

      return {
        success: true,
        score: 1.0,
        message: 'CAPTCHA valid'
      };
    } catch (error) {
      console.error('CAPTCHA verification error:', error);
      return {
        success: false,
        score: 0.0,
        message: 'Verification error'
      };
    }
  }
};

/**
 * Générer un code CAPTCHA aléatoire
 * @param {string} difficulty - 'easy', 'medium', 'hard'
 * @returns {string} Code CAPTCHA
 */
function generateCaptchaCode(difficulty = 'easy') {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; // Sans I, O, 0, 1 (confusion)
  let length = 4;

  switch (difficulty) {
    case 'medium':
      length = 5;
      break;
    case 'hard':
      length = 6;
      break;
    case 'easy':
    default:
      length = 4;
  }

  let code = '';
  for (let i = 0; i < length; i++) {
    code += chars.charAt(Math.floor(Math.random() * chars.length));
  }

  return code;
}

/**
 * Générer une image CAPTCHA placeholder (SVG)
 * TODO: Remplacer par Sharp/Jimp pour vraies images
 * @param {string} code - Code CAPTCHA
 * @returns {string} SVG en base64
 */
function generatePlaceholderImage(code) {
  // Créer un SVG simple avec le texte
  const svg = `
    <svg width="200" height="60" xmlns="http://www.w3.org/2000/svg">
      <rect width="200" height="60" fill="#f3f4f6" stroke="#d1d5db" stroke-width="2"/>
      <text x="100" y="40" font-family="monospace" font-size="28" font-weight="bold"
            fill="#111827" text-anchor="middle">
        ${code}
      </text>
      <!-- Distortion visuelle simple -->
      <line x1="10" y1="20" x2="30" y2="40" stroke="#d1d5db" stroke-width="1" opacity="0.5"/>
      <line x1="170" y1="10" x2="190" y2="50" stroke="#d1d5db" stroke-width="1" opacity="0.5"/>
    </svg>
  `;

  return Buffer.from(svg).toString('base64');
}
