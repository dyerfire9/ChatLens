const timestampPattern = String.raw`(?<date>\d{1,4}(?<separator>[/.-])\d{1,2}\k<separator>\d{1,4}),?\s+(?<time>\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?\s*m\.?)?)`
const androidHeader = new RegExp(String.raw`^${timestampPattern}\s+[-–—]\s+(?<entry>.*)$`, 'i')
const iosHeader = new RegExp(String.raw`^\[\s*${timestampPattern}\s*\]\s+(?<entry>.*)$`, 'i')
const senderPattern = /^(?<sender>.+?):[ \t]+(?<message>.*)$/
const directionMarks = /[\u061c\u200e\u200f\ufeff]/g
const groupNotice = /^(?:[^:]+? (?:changed|set) (?:the |this group's? )?(?:group )?(?:subject|name|description)(?: from| to)?|group (?:subject|name|description) (?:changed|was changed)(?: to)?)\s*:/i
const dateOrders = ['MDY', 'DMY']

export class ChatDateError extends Error {
  constructor(message, exampleDate) {
    super(message)
    this.exampleDate = exampleDate
  }
}

function calendarDate(yearText, month, day) {
  const year = Number(yearText) + (yearText.length === 2 ? 2000 : 0)
  if (year < 1 || month < 1 || month > 12 || day < 1) return null

  const date = new Date(0)
  date.setUTCFullYear(year, month - 1, day)
  if (date.getUTCMonth() !== month - 1) return null

  return date.toISOString().slice(0, 10)
}

function dateInterpretations(date, separator) {
  const [first, middle, last] = date.split(separator)
  if (first.length === 4 && last.length <= 2) {
    const isoDate = calendarDate(first, Number(middle), Number(last))
    return { MDY: isoDate, DMY: isoDate }
  }

  if (first.length > 2 || ![2, 4].includes(last.length)) return {}

  return {
    MDY: calendarDate(last, Number(first), Number(middle)),
    DMY: calendarDate(last, Number(middle), Number(first)),
  }
}

export function parseWhatsAppChat(text, dateOrder = 'AUTO') {
  const messages = []
  let currentMessage = null
  let possibleOrders = dateOrder === 'AUTO' ? dateOrders : [dateOrder]
  let exampleDate = null

  for (const [index, line] of text.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n').entries()) {
    const headerLine = line.replace(directionMarks, '')
    const header = (androidHeader.exec(headerLine) ?? iosHeader.exec(headerLine))?.groups

    if (!header) {
      currentMessage?.lines.push(line)
      continue
    }

    currentMessage = null
    if (groupNotice.test(header.entry)) continue

    // Find the entry in the original line to preserve marks within the message.
    let entryStart = headerLine.length - header.entry.length
    if (line !== headerLine) {
      for (const { index: offset } of line.matchAll(directionMarks)) {
        if (offset >= entryStart) break
        entryStart += 1
      }
    }
    const message = senderPattern.exec(line.slice(entryStart).replace(/^[\u061c\u200e\u200f\ufeff]+/, ''))?.groups
    if (!message?.sender.trim()) continue

    const [hour, minute, second = 0] = header.time.match(/\d+/g).map(Number)
    const invalidHour = /[ap]/i.test(header.time) ? hour < 1 || hour > 12 : hour > 23
    if (invalidHour || minute > 59 || second > 59) {
      throw new ChatDateError(`Invalid time ${header.time} on line ${index + 1}.`)
    }

    const dates = dateInterpretations(header.date, header.separator)
    if (!dates.MDY && !dates.DMY) {
      throw new ChatDateError(`The export contains an invalid date (${header.date}). Try a fresh WhatsApp export.`)
    }

    possibleOrders = possibleOrders.filter((order) => dates[order])
    if (!possibleOrders.length) {
      throw new ChatDateError(`The dates use inconsistent month and day order near ${header.date}. Try a fresh WhatsApp export.`)
    }

    if (!exampleDate && dates.MDY && dates.DMY && dates.MDY !== dates.DMY) {
      exampleDate = header.date
    }

    currentMessage = {
      id: index,
      date: header.date,
      dates,
      time: header.time,
      sender: message.sender.trim(),
      lines: [message.message],
    }
    messages.push(currentMessage)
  }

  if (possibleOrders.length > 1 && exampleDate) {
    throw new ChatDateError(`Choose how to read dates like ${exampleDate}.`, exampleDate)
  }

  return messages.map(({ lines, dates, ...message }) => ({
    ...message,
    isoDate: dates[possibleOrders[0]],
    text: lines.join('\n'),
  }))
}
