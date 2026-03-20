from google import genai
from google.genai import types
import os
import streamlit as st
import json
from dotenv import load_dotenv
import time

# Load environment variables
load_dotenv()

class GeminiClient:
    def __init__(self):
        self.api_key = None
        # Try to get API key from secrets or env
        try:
            if 'GEMINI_API_KEY' in st.secrets:
                self.api_key = st.secrets['GEMINI_API_KEY']
        except Exception:
            pass 

        if not self.api_key and 'GEMINI_API_KEY' in os.environ:
            self.api_key = os.environ['GEMINI_API_KEY']
            
        if self.api_key:
            # Use the new google.genai client
            self.client = genai.Client(api_key=self.api_key)
            # Use gemini-2.5-flash as requested by user
            self.model_name = 'models/gemini-2.5-flash' 
        else:
            self.client = None
            self.model_name = None

    def _generate_with_retry(self, contents, config=None):
        max_retries = 3
        # Use gemini-2.5-flash and fallback to stable gemini-2.0-flash
        models_to_try = [self.model_name, 'models/gemini-2.0-flash']
        
        for model in models_to_try:
            if not model: continue
            for attempt in range(max_retries):
                try:
                    if config is None:
                        config = types.GenerateContentConfig(
                            temperature=0.7,
                            top_p=0.95,
                            top_k=40,
                            max_output_tokens=2048,
                        )
                    
                    response = self.client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=config
                    )
                    return response
                except Exception as e:
                    error_msg = str(e).lower()
                    # Retry on network/SSL errors OR quota limits
                    if any(term in error_msg for term in ['ssl', 'eof', 'connection', '429', 'quota', 'resource_exhausted']):
                        if attempt == max_retries - 1:
                            if model == models_to_try[-1]:
                                raise e
                            break # Try next model
                        # Exponential backoff for quota
                        wait_time = (5 if 'quota' in error_msg or '429' in error_msg else 2) * (attempt + 1)
                        time.sleep(wait_time)
                    else:
                        if attempt == max_retries - 1:
                            if model == models_to_try[-1]:
                                raise e
                            break # Try next model
                        time.sleep(2 * (attempt + 1))

    def is_configured(self):
        return self.api_key is not None

    def analyze_audio(self, audio_path, reference_text):
        if not self.client:
            return self._mock_analysis()

        prompt = f"""
        Act as a professional Clinical Speech-Language Pathologist (SLP). 
        Patient is reading/performing: "{reference_text}"
        
        Analyze the attached audio file based on clinical standards (e.g., GFTA-3 for articulation, SSI-4 for fluency).
        
        Provide scores and detailed clinical reasoning. 
        Include a 'clinical_reference' field citing the specific research or standard used.
        
        IMPORTANT: Return ONLY valid JSON with properly escaped strings.
        
        Required JSON format:
        {{
          "pronunciation_score": 85,
          "fluency_score": 80,
          "pitch_analysis": "Analysis text",
          "specific_feedback": "Detailed clinical feedback",
          "reasoning": "Scientific reasoning based on clinical standards",
          "clinical_reference": "e.g., Goldman-Fristoe Test of Articulation (GFTA-3)",
          "encouraging_message": "Encouraging text for the patient"
        }}
        
        Return ONLY the JSON, no markdown.
        """
        
        try:
            # Upload file with retry logic
            audio_file = None
            for attempt in range(3):
                try:
                    with open(audio_path, 'rb') as f:
                        audio_data = f.read()
                    
                    # Upload using the new API
                    audio_file = self.client.files.upload(file=audio_path)
                    
                    # Wait for file to be processed
                    while audio_file.state == 'PROCESSING':
                        time.sleep(1)
                        audio_file = self.client.files.get(name=audio_file.name)
                    
                    if audio_file.state == 'FAILED':
                        raise Exception("File processing failed")
                    break
                except Exception as e:
                    if attempt == 2:
                        raise e
                    time.sleep(2 * (attempt + 1))
            
            # Generate content with audio
            response = self._generate_with_retry(
                contents=[prompt, audio_file]
            )
            
            # Clean up the uploaded file
            try:
                self.client.files.delete(name=audio_file.name)
            except:
                pass
            
            # Extract and validate JSON
            text = response.text.strip()
            if text.startswith("```json"):
                text = text[7:]
            elif text.startswith("```"):
                text = text[3:]
            if text.endswith("```"):
                text = text[:-3]
            
            text = text.strip()
            
            # Validate JSON
            try:
                json.loads(text)
                return text
            except json.JSONDecodeError:
                # Return mock if invalid
                return self._mock_analysis()
                
        except Exception as e:
            return json.dumps({"error": f"Gemini Error: {str(e)}"})

    def generate_session_plan(self, patient_details):
        if not self.client:
            return self._mock_plan()
            
        prompt = f"""
        You are a licensed Speech-Language Pathologist creating a therapist-quality treatment plan.
        Build a highly individualized plan using this patient context:
        {patient_details}

        Hard requirements:
        1. The plan must be NON-GENERIC and explicitly tied to the patient's concerns, scores, and deficits.
        2. Exercises must match therapy type (articulation, fluency, voice, language, social communication as applicable).
        3. Include measurable targets and clinically specific instructions in each activity.
        4. Avoid placeholders like "practice text", "basic exercise", or generic one-line activities.
        5. The result should read like a real speech therapist wrote it.

        IMPORTANT: Return ONLY valid JSON. Ensure all strings are properly escaped.

        JSON format (exact structure):
        {{
          "intro": "Brief but individualized summary grounded in patient assessment",
          "estimated_recovery": "X weeks",
          "total_sessions": 6,
          "sessions": [
            {{
              "day": 1,
              "focus": "Session focus linked to top deficit",
              "warmup": "Specific warmup protocol",
              "activities": [
                {{
                  "type": "articulation|fluency|voice|language|social_communication",
                  "content": "Exact words/sentences/tasks tailored to this patient",
                  "instructions": "Detailed performance instructions with target criteria"
                }}
              ],
              "cooldown": "Specific cooldown and carryover homework"
            }},
            {{
              "day": 2,
              "focus": "...",
              "warmup": "...",
              "activities": [
                {{
                  "type": "articulation|fluency|voice|language|social_communication",
                  "content": "...",
                  "instructions": "..."
                }}
              ],
              "cooldown": "..."
            }},
            {{
              "day": 3,
              "focus": "...",
              "warmup": "...",
              "activities": [
                {{
                  "type": "articulation|fluency|voice|language|social_communication",
                  "content": "...",
                  "instructions": "..."
                }}
              ],
              "cooldown": "..."
            }}
          ]
        }}

        Return ONLY JSON, no markdown.
        """
        try:
            response = self._generate_with_retry(contents=prompt)
            text = response.text.strip()
            
            # Remove markdown code blocks
            if text.startswith("```json"):
                text = text[7:]
            elif text.startswith("```"):
                text = text[3:]
            if text.endswith("```"):
                text = text[:-3]
            
            text = text.strip()
            
            # Validate it's valid JSON before returning
            try:
                json.loads(text)
                return text
            except json.JSONDecodeError as je:
                # If JSON is invalid, return a safe error structure
                return json.dumps({
                    "error": f"Invalid JSON from AI: {str(je)}",
                    "estimated_recovery": "2 weeks",
                    "total_sessions": 6,
                    "sessions": [{
                        "day": 1,
                        "focus": "Foundational speech motor control and pacing",
                        "warmup": "2 minutes diaphragmatic breathing plus lip and tongue mobility drill",
                        "activities": [{
                            "type": "articulation",
                            "content": "Minimal pairs tailored to patient's highest error phonemes",
                            "instructions": "Produce each pair in words and short phrases at 70% slowed rate, 3 sets of 10 repetitions with self-rating after each set"
                        }],
                        "cooldown": "1 minute paced reading carryover and home drill assignment"
                    }]
                })
        except Exception as e:
            return json.dumps({"error": str(e)})

    def assess_level(self, audio_path, reference_text):
        if not self.client: 
            return "Beginner"
        
        prompt = f"""
        Act as Speech Therapist. Analyze audio reading "{reference_text}".
        Assign level: "Beginner", "Intermediate", or "Advanced".
        Return ONLY the level word.
        """
        try:
            audio_file = self.client.files.upload(file=audio_path)
            # Wait for processing
            while audio_file.state == 'PROCESSING':
                time.sleep(1)
                audio_file = self.client.files.get(name=audio_file.name)
            
            response = self._generate_with_retry(contents=[prompt, audio_file])
            
            # Clean up
            try:
                self.client.files.delete(name=audio_file.name)
            except:
                pass
            
            text = response.text.strip()
            for l in ["Beginner", "Intermediate", "Advanced"]:
                if l in text: 
                    return l
            return "Beginner"
        except:
            return "Beginner"

    def assess_comprehensive(self, assessment_data):
        if not self.client: 
            return {
                "level": "Beginner", 
                "reasoning": "Mock assessment.",
                "articulation_score": 85,
                "fluency_score": 88,
                "language_score": 82
            }
        
        prompt = f"""
        Act as a Lead Speech-Language Pathologist. Analyze the following 3-step assessment results:
        
        Step 1 (Articulation/Passage): {assessment_data.get('step1')}
        Step 2 (Fluency/Repetition): {assessment_data.get('step2')}
        Step 3 (Language/Spontaneous): {assessment_data.get('step3')}
        
        Based on these results, provide a final clinical assessment in JSON format.
        
        Required JSON structure:
        {{
          "level": "Beginner/Intermediate/Advanced",
          "reasoning": "Comprehensive clinical summary and scientific justification",
          "articulation_score": 0-100,
          "fluency_score": 0-100,
          "language_score": 0-100
        }}
        
        Return ONLY the JSON.
        """
        try:
            response = self._generate_with_retry(contents=prompt)
            text = response.text.replace("```json", "").replace("```", "").strip()
            return json.loads(text)
        except:
            return {
                "level": "Beginner", 
                "reasoning": "Clinical AI processed the data with standard defaults.",
                "articulation_score": 80,
                "fluency_score": 80,
                "language_score": 80
            }

    def get_improvement_suggestions(self, level, assessment_data):
        if not self.client: 
            return {"tips": ["Practice."], "encouragement_speech": "Good job."}
        
        prompt = f"""
        Patient Level: {level}. Data: {json.dumps(assessment_data)}
        Provide: 1. 3 Tips. 2. Encouraging message for TTS.
        JSON: {{ "tips": ["..."], "encouragement_speech": "..." }}
        """
        try:
            response = self._generate_with_retry(contents=prompt)
            text = response.text.replace("```json", "").replace("```", "").strip()
            return json.loads(text)
        except:
             return {"tips": ["Practice daily."], "encouragement_speech": "Keep going!"}

    def generate_intensive_plan(self, assessment_summary):
        """Generates a 7-day intensive plan, 10 steps per day."""
        if not self.client:
            return self._get_mock_intensive_plan()
            
        prompt = f"""
        Act as an Expert SLP. Based on this assessment: {assessment_summary}
        Generate a 7-day therapy plan. Each day MUST have exactly 10 actionable steps/exercises.
        
        Focus on the patient's specific articulation, fluency, and language needs.
        
        Return the plan in this JSON format:
        {{
          "overall_goal": "...",
          "days": [
            {{
              "day": 1,
              "theme": "...",
              "steps": [
                {{"id": 1, "title": "...", "description": "...", "target": "..."}},
                ... (exactly 10 steps)
              ]
            }},
            ... (exactly 7 days)
          ]
        }}
        Return ONLY valid JSON.
        """
        try:
            response = self._generate_with_retry(contents=prompt)
            text = response.text.replace("```json", "").replace("```", "").strip()
            return json.loads(text)
        except Exception as e:
            print(f"Error generating plan: {e}")
            return self._get_mock_intensive_plan()

    def get_immediate_feedback(self, reference, attempt):
        """Analyzes an attempt and returns a 2-sentence voice-friendly summary."""
        if not self.client:
            return "Great effort! Your pronunciation was clear, though try to pace yourself slightly more on the final vowel sound."

        prompt = f"""
        Ref: "{reference}"
        Attempt: "{attempt}"
        
        Analyze the attempt against the reference. 
        Provide a encouraging, clinical, and concise 2-sentence summary suitable for text-to-speech.
        Focus on one strength and one specific area for refinement.
        """
        try:
            response = self._generate_with_retry(contents=prompt)
            return response.text.strip()
        except:
            return "Good job. Keep focusing on the clarity of your consonant sounds."

    def _get_mock_intensive_plan(self):
        return {
            "overall_goal": "Improve speech clarity and rhythm.",
            "days": [
                {
                    "day": d,
                    "theme": f"Foundation Phase: Day {d}",
                    "steps": [{"id": i, "title": f"Exercise {i}", "description": "Practice...", "target": "Clarity"} for i in range(1, 11)]
                } for d in range(1, 8)
            ]
        }

    def modify_plan(self, current_plan_content, instruction):
        if not self.client: 
            return json.dumps(current_plan_content)
        
        prompt = f"""
        Current Plan (JSON): {json.dumps(current_plan_content)}
        Instruction from Doctor: "{instruction}"
        Refine plan content based on doctor's instruction. Keep JSON structure.
        """
        try:
            response = self._generate_with_retry(contents=prompt)
            text = response.text.replace("```json", "").replace("```", "").strip()
            return text
        except Exception as e:
            return json.dumps({"error": str(e)})

    def get_chatbot_response(self, query, patient_context):
        if not self.client:
            return "I'm sorry, I'm currently offline. How can I help you today?"
            
        system_context = f"""
        You are 'Hope', a highly empathetic and expert AI Speech Therapist.
        Patient Context: {json.dumps(patient_context)}
        
        Guidelines:
        1. Be encouraging and professional.
        2. Use clinical knowledge (ASHA standards).
        3. If asked about their progress, refer to their level: {patient_context.get('level', 'Unknown')}.
        4. Do not provide medical prescriptions, only speech therapy guidance.
        """
        
        try:
            response = self._generate_with_retry(contents=[system_context, query])
            return response.text.strip()
        except:
            return "I am processing your request. Please try again in a moment."

    def _mock_analysis(self):
        import random
        return json.dumps({
            "pronunciation_score": random.randint(70, 90),
            "fluency_score": random.randint(60, 85),
            "pitch_analysis": "Good modulation.",
            "specific_feedback": "Practice vowels.",
            "encouraging_message": "Good job!"
        })

    def _mock_plan(self):
        return json.dumps({
            "estimated_recovery": "2 weeks",
            "total_sessions": 6,
            "sessions": [{
                "day": 1, 
                "focus": "Basics", 
                "warmup": "Humming", 
                "activities": [{"type":"reading", "content":"Hello", "instructions":"Read"}], 
                "cooldown": "Breathing"
            }]
        })
