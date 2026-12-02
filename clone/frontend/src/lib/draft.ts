import type { Channel, ScriptBundle } from './types'

/**
 * Client-side first draft of a script from the hiring brief.
 * shortcut: template-based, not LLM-written; swap for a server-side generator (e.g. /v1/ai/draft-agent) when the backend offers one.
 */
export function draftBundle(b: { name: string; role: string; business: string; description: string; language: string; channel: Channel }): ScriptBundle {
  const who = `${b.name}${b.role ? `, ${b.role}` : ''} at ${b.business || 'our company'}`
  const opener = {
    bulk: `Namaste {{name}}, this is ${b.name} calling from ${b.business || 'our team'}. Is this a good time to talk for two minutes?`,
    instant: `Namaste {{name}}, this is ${b.name} from ${b.business || 'our team'}. You just enquired with us — I'm calling to help right away. Is now a good time?`,
    inbound: `Namaste, thank you for calling ${b.business || 'us'}. This is ${b.name}. How can I help you today?`,
  }[b.channel]
  const sections = [
    { key: 'opening', heading: 'Opening', prompt: `Greet warmly in ${b.language}, confirm you are speaking to the right person, and ask if it is a good time. If not, ask when to call back.` },
    { key: 'discovery', heading: 'Understand their need', prompt: 'Ask one question at a time to understand what they are looking for. Listen and acknowledge before moving on.' },
    { key: 'pitch', heading: 'Explain the offer', prompt: `Based on what they said, explain briefly and clearly. The job: ${b.description.trim()}` },
    { key: 'close', heading: 'Next step', prompt: 'Agree a concrete next step (visit, demo, callback time). Confirm details back to them, thank them and end politely.' },
  ]
  return {
    name: b.name,
    role: b.role,
    language: b.language,
    channel: b.channel,
    welcome_message: opener,
    agent_information: `You are ${who}. Speak naturally in ${b.language}; switch to English if the caller does. Never invent prices or promises not listed in your facts.`,
    script: sections.map((s, i) => `${i + 1}. ${s.heading}: ${s.prompt}`).join('\n'),
    sections,
    variables: [
      { key: 'interest_level', label: 'Interest level', required: true },
      { key: 'callback_time', label: 'Preferred callback time', required: false },
      { key: 'notes', label: 'Key details shared', required: false },
    ],
  }
}
