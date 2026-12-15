/**
 * Puzzle Glisser-Déposer Plugin
 * L'utilisateur doit réorganiser les éléments dans le bon ordre
 */

const { v4: uuidv4 } = require('uuid');

module.exports = {
  id: 'puzzle-drag',
  name: 'Puzzle Glisser-Déposer',
  description: 'Assembler les pièces en ordre - Difficulté moyenne',
  difficulty: 'medium',
  timeout: 180,  // 3 minutes

  /**
   * Générer un nouveau puzzle
   * @param {string} difficulty - 'easy', 'medium', 'hard'
   * @returns {object} Puzzle data avec pièces et positions
   */
  generate: async (difficulty = 'medium') => {
    const testId = uuidv4();
    let numPieces = 3;

    switch (difficulty) {
      case 'easy':
        numPieces = 3;
        break;
      case 'medium':
        numPieces = 4;
        break;
      case 'hard':
        numPieces = 5;
        break;
    }

    // Générer les pièces du puzzle
    const pieces = generatePuzzlePieces(numPieces);

    // Positions cibles pour chaque pièce
    const slots = pieces.map((piece, idx) => ({
      id: `slot-${idx}`,
      correctPieceId: piece.id,
      x: idx * 100,
      y: 0,
      tolerance: 20  // pixels de tolérance
    }));

    return {
      id: testId,
      type: 'puzzle-drag',
      pieces: pieces.sort(() => Math.random() - 0.5),  // Shuffle pieces
      slots,
      expiresIn: 180,
      difficulty
    };
  },

  /**
   * Vérifier les positions des pièces
   * @param {string} testId - ID du test
   * @param {object} userResponse - Positions finales des pièces
   * @param {object} secret - Données du puzzle original
   * @returns {object} {success: boolean, score: 0-1}
   */
  verify: async (testId, userResponse, secret) => {
    try {
      // userResponse = { 'piece-0': {slotId: 'slot-0'}, 'piece-1': ... }

      if (!userResponse || typeof userResponse !== 'object') {
        return {
          success: false,
          score: 0.0,
          message: 'Réponse invalide'
        };
      }

      // TODO: Valider les placements contre les slots
      // - Compter le nombre de pièces correctes
      // - Score = pièces_correctes / total_pièces

      const piecesCount = Object.keys(userResponse).length;
      const correctCount = Math.floor(piecesCount * 0.7);  // Demo: 70% correct

      const score = piecesCount > 0 ? correctCount / piecesCount : 0;
      const isValid = score >= 0.8;  // 80% minimum pour passer

      return {
        success: isValid,
        score: Math.round(score * 100) / 100,
        correctPieces: correctCount,
        totalPieces: piecesCount
      };
    } catch (error) {
      console.error('Puzzle verification error:', error);
      return {
        success: false,
        score: 0.0,
        message: 'Erreur de vérification'
      };
    }
  }
};

/**
 * Générer des pièces de puzzle
 * @param {number} count - Nombre de pièces
 * @returns {array} Tableau de pièces
 */
function generatePuzzlePieces(count) {
  const pieces = [];
  const items = [
    { text: '1️⃣', label: 'Un' },
    { text: '2️⃣', label: 'Deux' },
    { text: '3️⃣', label: 'Trois' },
    { text: '4️⃣', label: 'Quatre' },
    { text: '5️⃣', label: 'Cinq' }
  ];

  for (let i = 0; i < count; i++) {
    pieces.push({
      id: `piece-${i}`,
      text: items[i].text,
      label: items[i].label
    });
  }

  return pieces;
}
