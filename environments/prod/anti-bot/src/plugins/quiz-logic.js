/**
 * Quiz Psychotechnique Plugin
 * Questions de logique et raisonnement pour vérification anti-bot
 */

const { v4: uuidv4 } = require('uuid');

module.exports = {
  id: 'quiz-logic',
  name: 'Quiz de Logique',
  description: 'Questions de raisonnement - Difficulté haute',
  difficulty: 'hard',
  timeout: 600,  // 10 minutes

  /**
   * Générer un nouveau quiz
   * @param {string} difficulty - 'easy', 'medium', 'hard'
   * @returns {object} Quiz data avec questions
   */
  generate: async (difficulty = 'hard') => {
    const testId = uuidv4();
    let numQuestions = 2;

    switch (difficulty) {
      case 'easy':
        numQuestions = 2;
        break;
      case 'medium':
        numQuestions = 3;
        break;
      case 'hard':
        numQuestions = 4;
        break;
    }

    // Sélectionner des questions aléatoires
    const questions = selectRandomQuestions(numQuestions, difficulty);

    return {
      id: testId,
      type: 'quiz-logic',
      questions: questions.map(q => ({
        id: q.id,
        text: q.text,
        options: q.options
      })),
      expiresIn: 600,
      difficulty
    };
  },

  /**
   * Vérifier les réponses
   * @param {string} testId - ID du test
   * @param {object} userResponse - Réponses de l'utilisateur
   * @param {object} secret - Questions correctes
   * @returns {object} {success: boolean, score: 0-1}
   */
  verify: async (testId, userResponse, secret) => {
    try {
      // userResponse = { 'q1': 0, 'q2': 1, 'q3': 2 }

      if (!userResponse || typeof userResponse !== 'object') {
        return {
          success: false,
          score: 0.0,
          message: 'Réponses invalides'
        };
      }

      // TODO: Vérifier les réponses contre les questions correctes
      // - Compter les bonnes réponses
      // - Score = bonnes_réponses / total_questions

      const answerCount = Object.keys(userResponse).length;
      const correctCount = Math.ceil(answerCount * 0.75);  // Demo: 75% correct

      const score = answerCount > 0 ? correctCount / answerCount : 0;
      const isValid = score >= 0.75;  // 75% minimum pour passer

      return {
        success: isValid,
        score: Math.round(score * 100) / 100,
        correctAnswers: correctCount,
        totalAnswers: answerCount
      };
    } catch (error) {
      console.error('Quiz verification error:', error);
      return {
        success: false,
        score: 0.0,
        message: 'Erreur de vérification'
      };
    }
  }
};

/**
 * Questions de logique disponibles
 */
const QUIZ_QUESTIONS = {
  easy: [
    {
      id: 'q1',
      text: 'Si A > B et B > C, alors:',
      options: ['A > C', 'A < C', 'A = C'],
      correctIndex: 0
    },
    {
      id: 'q2',
      text: 'Quel nombre continue la série: 2, 4, 8, 16, ?',
      options: ['24', '32', '20'],
      correctIndex: 1
    }
  ],
  medium: [
    {
      id: 'q3',
      text: 'Tous les chats sont des animaux. Minou est un chat. Donc:',
      options: ['Minou n\'est pas un animal', 'Minou est un animal', 'On ne peut pas savoir'],
      correctIndex: 1
    },
    {
      id: 'q4',
      text: 'Pierre a 3 fois l\'âge de Marie. Dans 5 ans, il aura 2 fois son âge. Quel est l\'âge actuel de Marie?',
      options: ['5 ans', '10 ans', '15 ans'],
      correctIndex: 0
    }
  ],
  hard: [
    {
      id: 'q5',
      text: 'Quel est le nombre manquant: 1, 1, 2, 3, 5, 8, 13, ?',
      options: ['19', '20', '21'],
      correctIndex: 2
    },
    {
      id: 'q6',
      text: 'Un logicien ne peut pas affirmer une proposition qui contredit:',
      options: ['Ses opinions personnelles', 'La logique et les faits', 'Ce qu\'on lui demande'],
      correctIndex: 1
    }
  ]
};

/**
 * Sélectionner des questions aléatoires
 * @param {number} count - Nombre de questions
 * @param {string} difficulty - Niveau de difficulté
 * @returns {array} Tableau de questions
 */
function selectRandomQuestions(count, difficulty = 'hard') {
  const questions = QUIZ_QUESTIONS[difficulty] || QUIZ_QUESTIONS.hard;
  const selected = [];

  for (let i = 0; i < count && i < questions.length; i++) {
    selected.push(questions[i]);
  }

  return selected;
}
