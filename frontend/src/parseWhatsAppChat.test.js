import test from 'node:test'
import assert from 'node:assert/strict'
import { parseWhatsAppChat, ChatDateError } from './parseWhatsAppChat.js'

test('validates both clock formats', () => {
  for (const time of ['29:77', '24:00', '00:01 AM', '13:02 pm', '10:60', '11:59:60']) {
    assert.throws(() => parseWhatsAppChat('12/28/26, ' + time + ' - A: hi'), /Invalid time/)
  }
  for (const time of ['0:00', '23:59:59', '12:00 a.m.', '1:15 PM']) {
    assert.equal(parseWhatsAppChat('[12/28/26, ' + time + '] A: hi')[0].time, time)
  }
})

test('preserves multiline text and resolves ambiguous dates', () => {
  const chat = '02/03/26, 12:00 - A: Hi\r\nthere'
  assert.throws(() => parseWhatsAppChat(chat), ChatDateError)
  assert.equal(parseWhatsAppChat(chat, 'DMY')[0].isoDate, '2026-03-02')
  assert.equal(parseWhatsAppChat(chat, 'MDY')[0].isoDate, '2026-02-03')
  assert.equal(parseWhatsAppChat(chat, 'MDY')[0].text, 'Hi\nthere')
})
