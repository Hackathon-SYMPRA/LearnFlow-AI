import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { aiService } from '@/services';
import { useApp } from '@/contexts/AppContext';

const SympraVoiceContext = createContext(undefined);

export const useSympraVoice = () => {
  const context = useContext(SympraVoiceContext);
  if (!context) {
    throw new Error('useSympraVoice must be used within a SympraVoiceProvider');
  }
  return context;
};

export const SympraVoiceProvider = ({ children }) => {
  const { appSettings } = useApp();
  const [transcript, setTranscript] = useState('');
  const [listening, setListening] = useState(false);
  const [browserSupportsSpeechRecognition, setBrowserSupportsSpeechRecognition] = useState(true);
  const [isMicrophoneAvailable, setIsMicrophoneAvailable] = useState(true);

  const [agentState, setAgentState] = useState('idle'); // idle, listening, processing, speaking
  const [currentTask, setCurrentTask] = useState(null); // The intent data sent to pages
  const [isAssistantActive, setIsAssistantActive] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  const silenceTimer = useRef(null);
  const wakeWordDetectedRef = useRef(false);
  const recognitionRef = useRef(null);
  const isAssistantActiveRef = useRef(isAssistantActive);
  const isSpeakingRef = useRef(false);

  useEffect(() => {
    isAssistantActiveRef.current = isAssistantActive;
  }, [isAssistantActive]);

  useEffect(() => {
    return () => {
      if (silenceTimer.current) {
        clearTimeout(silenceTimer.current);
      }
    };
  }, []);

  const resetTranscript = useCallback(() => {
    setTranscript('');
  }, []);

  // Initialize Native Speech Recognition
  useEffect(() => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      setBrowserSupportsSpeechRecognition(false);
      return;
    }

    const recognition = new SR();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = 'en-IN';

    recognition.onstart = () => {
      setListening(true);
      setIsMicrophoneAvailable(true);
    };

    recognition.onresult = (event) => {
      let finalStr = '';
      let interimStr = '';
      const startIdx = typeof event.resultIndex === 'number' ? event.resultIndex : 0;
      for (let i = startIdx; i < event.results.length; i++) {
        if (event.results[i].isFinal) {
          finalStr += event.results[i][0].transcript + ' ';
        } else {
          interimStr += event.results[i][0].transcript + ' ';
        }
      }
      const currentTranscript = (finalStr || interimStr).trim();
      if (currentTranscript) {
        setTranscript(currentTranscript);
      }
    };

    recognition.onerror = (event) => {
      console.error("[SympraVoice] Native Speech Error:", event.error);
      if (event.error === 'not-allowed') {
        setIsMicrophoneAvailable(false);
        setIsAssistantActive(false);
      }
    };

    recognition.onend = () => {
      setListening(false);
      if (isAssistantActiveRef.current && !isSpeakingRef.current) {
        try {
          recognition.start();
        } catch (e) {
          console.error("Failed to auto-restart mic", e);
        }
      }
    };

    recognitionRef.current = recognition;

    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore
        }
      }
    };
  }, []);

  const cleanMarkdownForSpeech = (text) => {
    if (!text) return "";
    return text.replace(/[*_~`#]/g, '').trim();
  };

  const speak = useCallback((text) => {
    return new Promise((resolve) => {
      if (appSettings?.ai_voice_responses === false) {
        resolve();
        return;
      }
      isSpeakingRef.current = true;
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore if recognition is not active
        }
      }

      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
        const cleanText = cleanMarkdownForSpeech(text);
        const utterance = new SpeechSynthesisUtterance(cleanText);
        const langMap = { hindi: 'hi-IN', marathi: 'mr-IN', english: 'en-IN' };
        const targetLang = langMap[String(appSettings?.language || 'English').toLowerCase()] || 'en-IN';
        utterance.lang = targetLang;
        const speedMap = { slow: 0.8, normal: 1.0, fast: 1.25 };
        utterance.rate = speedMap[String(appSettings?.voice_speed || 'Normal').toLowerCase()] || 1.0;

        const voices = window.speechSynthesis.getVoices();
        if (voices.length > 0) {
          let selectedVoice = voices.find(v => v.lang.includes(targetLang) && v.name.includes('Google'));
          if (!selectedVoice) {
            selectedVoice = voices.find(v => v.lang.includes(targetLang));
          }
          if (selectedVoice) {
            utterance.voice = selectedVoice;
            utterance.lang = selectedVoice.lang;
          }
        }

        const finish = () => {
          isSpeakingRef.current = false;
          if (isAssistantActiveRef.current && recognitionRef.current) {
            try {
              recognitionRef.current.start();
            } catch {
              // ignore if already listening
            }
          }
          resolve();
        };

        utterance.onend = finish;
        utterance.onerror = finish;
        window.speechSynthesis.speak(utterance);
      } else {
        isSpeakingRef.current = false;
        if (isAssistantActiveRef.current && recognitionRef.current) {
          try {
            recognitionRef.current.start();
          } catch {
            // ignore if already listening
          }
        }
        resolve();
      }
    });
  }, [appSettings?.ai_voice_responses, appSettings?.language, appSettings?.voice_speed]);

  const handleIntentExecution = useCallback((intentData) => {
    const { intent } = intentData;
    setCurrentTask(intentData);

    switch (intent) {
      case 'CHAT': navigate('/chat'); break;
      case 'GENERATE_NOTES': navigate('/notes'); break;
      case 'AI_TEACHER_TEST': navigate('/ai-teacher'); break;
      case 'GENERATE_QUIZ': navigate('/quiz'); break;
      case 'GENERATE_FLASHCARDS': navigate('/flashcards'); break;
      case 'GENERATE_MINDMAP': navigate('/mindmap'); break;
      default: break;
    }
    resetTranscript();
    wakeWordDetectedRef.current = false;
    setAgentState('idle');
  }, [navigate, resetTranscript]);

  const processCommand = useCallback(async (commandText) => {
    setAgentState('processing');
    try {
      const res = await aiService.parseVoiceIntent(commandText, location.pathname);
      const intentData = res?.data;
      if (intentData) {
        setAgentState('speaking');
        await speak(intentData.speech_reply || 'Processing your request.');
        handleIntentExecution(intentData);
      } else {
        setAgentState('speaking');
        await speak("I'm sorry, I couldn't understand that.");
        wakeWordDetectedRef.current = false;
        setAgentState('idle');
      }
    } catch {
      setAgentState('speaking');
      await speak("Sorry, I encountered an error connecting to my server.");
      wakeWordDetectedRef.current = false;
      setAgentState('idle');
    }
  }, [location.pathname, speak, handleIntentExecution]);

  const completeTask = useCallback(() => {
    setCurrentTask(null);
  }, []);

  useEffect(() => {
    if (!transcript) return;
    const lowerTranscript = transcript.toLowerCase();

    const wakeWords = [
      'hi sympra', 'hello sympra', 'ok sympra', 'hey sympra',
      'hi simpra', 'hello simpra', 'ok simpra', 'hey simpra',
      'hi simran', 'hi supra', 'hi zebra', 'ok supra', 'ok simran',
      'hi simple', 'hello simple', 'hi simra', 'hello simra', 'ok simra',
      'hi shimpra', 'hello shimpra', 'ok shimpra',
      'hi sampra', 'hello sampra', 'ok sampra', 'hey sampra',
      'hi cimpra', 'hello cimpra', 'ok cimpra', 'hey cimpra',
      'hi shipra', 'hello shipra', 'ok shipra', 'hey shipra',
      'hi simba', 'hello simba', 'ok simba', 'hey simba',
      'hi synpra', 'hello synpra', 'ok synpra', 'hey synpra',
      'hi supreme', 'hello supreme', 'ok supreme', 'hey supreme'
    ];

    const deactivateWords = ['deactivate', 'stop listening', 'stop sympra', 'sympra stop', 'simpra stop', 'ok stop', 'band kara', 'band ho', 'close sympra'];
    if (deactivateWords.some(w => lowerTranscript.includes(w))) {
      if (silenceTimer.current) clearTimeout(silenceTimer.current);
      wakeWordDetectedRef.current = false;
      setIsAssistantActive(false);
      setAgentState('idle');
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore if recognition is not active
        }
      }
      resetTranscript();
      speak("Assistant deactivated.");
      return;
    }

    if (agentState === 'idle') {
      const matchedWord = wakeWords.find(w => lowerTranscript.includes(w));
      if (matchedWord) {
        if ('speechSynthesis' in window) window.speechSynthesis.cancel();
        
        const startIndex = lowerTranscript.indexOf(matchedWord) + matchedWord.length;
        const afterText = lowerTranscript.substring(startIndex).trim();

        wakeWordDetectedRef.current = true;
        resetTranscript();

        if (afterText.length > 2) {
          if (silenceTimer.current) clearTimeout(silenceTimer.current);
          processCommand(afterText);
        } else {
          setAgentState('speaking');
          speak("Hello, this is Sympra created by Team Sympra to help you in LearnFlow. How can I help you?")
            .then(() => {
              resetTranscript();
              setAgentState('listening');
            });
        }
        return;
      }
    }

    if (agentState === 'listening' && wakeWordDetectedRef.current) {
      if (silenceTimer.current) clearTimeout(silenceTimer.current);
      silenceTimer.current = setTimeout(() => {
        if (transcript.trim().length > 0) {
          setAgentState('processing');
          processCommand(transcript);
          resetTranscript();
        }
      }, 1500);
    }
  }, [transcript, agentState, resetTranscript, speak, processCommand]);

  // Synchronous activation for strict browser policies
  const activateAssistant = useCallback(() => {
    if (appSettings?.voice_input === false) {
      return;
    }
    setIsAssistantActive(true);
    if (recognitionRef.current && !listening) {
      try {
        const langMap = { hindi: 'hi-IN', marathi: 'mr-IN', english: 'en-IN' };
        recognitionRef.current.lang = langMap[String(appSettings?.language || 'English').toLowerCase()] || 'en-IN';
        recognitionRef.current.start();
      } catch (e) {
        console.error("Manual start failed", e);
      }
    }
  }, [listening, appSettings?.voice_input, appSettings?.language]);

  // Watch for deactivation manually triggered elsewhere
  useEffect(() => {
    if (!isAssistantActive && listening && recognitionRef.current) {
      recognitionRef.current.stop();
    }
  }, [isAssistantActive, listening]);

  const value = {
    agentState,
    currentTask,
    completeTask,
    speak,
    browserSupportsSpeechRecognition,
    isMicrophoneAvailable,
    listening,
    transcript,
    isAssistantActive,
    setIsAssistantActive,
    activateAssistant
  };

  return (
    <SympraVoiceContext.Provider value={value}>
      {children}
    </SympraVoiceContext.Provider>
  );
};
