const timestampPattern = String.raw`(?<date>\d{1,4}([/.-])\d{1,2}\2\d{1,4}),?\s+(?<time>\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?)`
const androidHeader = new RegExp(String.raw`^${timestampPattern}\s+-[ \t]+(?<entry>.*)$`, 'i')
const iosHeader = new RegExp(String.raw`^\[${timestampPattern}\][ \t]+(?<entry>.*)$`, 'i')
const senderPattern = /^(?<sender>.+?):[ \t]+(?<message>.*)$/

export function parseWhatsAppChat(text) {
  const messages = []
  let currentMessage = null

  for (const [index, line] of text.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n').entries()) {
    // Some WhatsApp exports prefix records with invisible direction marks.
    const headerLine = line.replace(/^[\u200e\u200f\ufeff]+/, '')
    const header = (androidHeader.exec(headerLine) ?? iosHeader.exec(headerLine))?.groups

    if (!header) {
      currentMessage?.lines.push(line)
      continue
    }

    const message = senderPattern.exec(header.entry)?.groups
    const sender = message?.sender.trim()
    // Timestamped notices without a sender end the previous message.
    currentMessage = null

    if (sender) {
      currentMessage = {
        id: index,
        date: header.date,
        time: header.time,
        sender,
        lines: [message.message],
      }
      messages.push(currentMessage)
    }
  }

  return messages.map(({ lines, ...message }) => ({ ...message, text: lines.join('\n') }))
}
