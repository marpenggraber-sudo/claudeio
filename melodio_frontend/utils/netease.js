/**
 * utils/netease.js
 * 音乐 API 封装层 - 适配 MS_Melodio 后端
 *
 * 所有网易云音乐相关的 API 请求都通过 MS_Melodio 后端处理
 */

const api = require('./api.js')
const mockData = require('./mockData.js')

// =====================  配置区  =====================
const USE_MOCK = false  // 开发阶段设为 true；部署时改为 false
// ====================  配置区结束  ====================

// ====================  辅助函数  ====================

function delay(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

// ====================  API 方法  ====================

/**
 * 搜索歌曲
 * @param {string} keywords - 搜索关键词
 * @returns {Promise<Array>} 歌曲列表
 */
async function searchSongs(keywords) {
  if (USE_MOCK) {
    // 模拟网络延迟
    await delay(300 + Math.random() * 400)
    return mockData.getMockSearchResults(keywords)
  }

  try {
    const result = await api.searchSongs(keywords)
    // MS_Melodio 返回格式: { songs: [...] }
    return result.songs || []
  } catch (error) {
    console.error('[netease] 搜索歌曲失败:', error)
    return []
  }
}

/**
 * 获取歌曲播放 URL
 * @param {number} songId
 * @param {number} userId - 用户ID，用于获取认证cookie
 * @returns {Promise<string|null>} 音频 URL，无版权返回 null
 */
async function getSongUrl(songId, userId) {
  if (USE_MOCK) {
    await delay(200)
    return mockData.MOCK_AUDIO_URL
  }

  try {
    const result = await api.getPlayUrl(songId, userId)
    // MS_Melodio 返回格式: { songId: xxx, url: "..." }
    const url = result.url
    if (!url) {
      console.warn(`[netease] 歌曲 ${songId} 无播放版权`)
      return null
    }
    return url
  } catch (error) {
    console.error('[netease] 获取播放链接失败:', error)
    return null
  }
}

/**
 * 获取歌曲详情（封面、专辑、时长等）
 * @param {number|Array<number>} ids - 歌曲 ID 或 ID 数组
 * @returns {Promise<Object|Array>}
 */
async function getSongDetail(ids) {
  if (USE_MOCK) {
    await delay(150)
    const idList = Array.isArray(ids) ? ids : [ids]
    const songs = mockData.MOCK_SONGS.filter(s => idList.includes(s.id))
    if (songs.length === 1) return songs[0]
    if (songs.length > 1) return songs
    return mockData.MOCK_SONGS[0]
  }

  // MS_Melodio 暂时不提供歌曲详情接口，需要从搜索结果中获取
  // 这里返回一个空对象，实际使用时应该从搜索结果缓存中获取
  console.warn('[netease] getSongDetail 暂未实现，建议从搜索结果中缓存歌曲信息')
  return Array.isArray(ids) ? [] : {}
}

/**
 * 获取歌词
 * @param {number} songId
 * @returns {Promise<string>} LRC 格式歌词
 */
async function getLyric(songId) {
  if (USE_MOCK) {
    await delay(200)
    if (songId === 190137) return mockData.MOCK_LYRIC_QINGTIAN
    return '[00:00.00]该歌曲暂无歌词'
  }

  try {
    const result = await api.getLyric(songId)
    // MS_Melodio 返回格式可能是 { lrc: { lyric: "..." } } 或直接字符串
    if (typeof result === 'string') {
      return result
    }
    return result.lrc?.lyric || result.lyric || '[00:00.00]该歌曲暂无歌词'
  } catch (error) {
    console.error('[netease] 获取歌词失败:', error)
    return '[00:00.00]获取歌词失败'
  }
}

/**
 * 获取用户歌单列表
 * @param {number} uid - 用户 ID
 * @returns {Promise<Array>} 歌单列表
 */
async function getUserPlaylist(uid) {
  if (USE_MOCK) {
    await delay(300)
    return mockData.MOCK_PLAYLISTS
  }

  // MS_Melodio 暂时不提供歌单接口
  // 可以通过播放历史来模拟
  try {
    const history = await api.getPlayHistory(uid)
    // 将播放历史转换为歌单格式
    return [{
      id: 'history',
      name: '播放历史',
      trackCount: history.length,
      tracks: history
    }]
  } catch (error) {
    console.error('[netease] 获取歌单失败:', error)
    return []
  }
}

/**
 * 获取歌单详情
 * @param {number} playlistId
 * @returns {Promise<Object>}
 */
async function getPlaylistDetail(playlistId) {
  if (USE_MOCK) {
    await delay(300)
    const playlist = mockData.MOCK_PLAYLISTS.find(p => p.id === playlistId)
    return playlist || mockData.MOCK_PLAYLISTS[0]
  }

  // MS_Melodio 暂时不提供歌单详情接口
  console.warn('[netease] getPlaylistDetail 暂未实现')
  return {}
}

/**
 * 获取根据心情/场景推荐的歌曲
 * @param {string} mood - 心情
 * @param {string} scene - 场景
 * @returns {Promise<Array>}
 */
async function getRecommendByMood(mood, scene) {
  if (USE_MOCK) {
    await delay(400)
    return mockData.getMockRecommendByMood(mood, scene)
  }

  // 使用 AI 服务进行智能推荐
  try {
    const keywords = [mood, scene].filter(Boolean).join(' ')
    const message = `推荐一些${keywords}的歌曲`

    const result = await api.aiChat(message)

    // AI 返回的歌曲列表
    if (result.songs && result.songs.length > 0) {
      return result.songs
    }

    // 如果 AI 没有返回歌曲，fallback 到搜索
    return searchSongs(keywords)
  } catch (error) {
    console.error('[netease] 推荐失败:', error)
    // Fallback 到搜索
    const kw = [mood, scene].filter(Boolean).join(' ')
    return searchSongs(kw)
  }
}

/**
 * 记录播放历史
 * @param {Object} playData - 播放数据
 * @returns {Promise<boolean>}
 */
async function recordPlayHistory(playData) {
  if (USE_MOCK) {
    await delay(100)
    return true
  }

  try {
    await api.recordPlayHistory(playData)
    return true
  } catch (error) {
    console.error('[netease] 记录播放历史失败:', error)
    return false
  }
}

/**
 * 获取播放历史
 * @param {number} userId
 * @returns {Promise<Array>}
 */
async function getPlayHistory(userId) {
  if (USE_MOCK) {
    await delay(200)
    return []
  }

  try {
    const history = await api.getPlayHistory(userId)
    return history || []
  } catch (error) {
    console.error('[netease] 获取播放历史失败:', error)
    return []
  }
}

/**
 * 清空播放历史
 * @param {number} userId
 * @returns {Promise<boolean>}
 */
async function clearPlayHistory(userId) {
  if (USE_MOCK) {
    await delay(100)
    return true
  }

  try {
    await api.clearPlayHistory(userId)
    return true
  } catch (error) {
    console.error('[netease] 清空播放历史失败:', error)
    return false
  }
}

/**
 * 获取用户偏好分析
 * @param {number} userId
 * @returns {Promise<Object>}
 */
async function getUserPreference(userId) {
  if (USE_MOCK) {
    await delay(200)
    return { favoriteArtists: [], favoriteGenres: [] }
  }

  try {
    const preference = await api.getUserPreference(userId)
    return preference || {}
  } catch (error) {
    console.error('[netease] 获取用户偏好失败:', error)
    return {}
  }
}

// ====================  LRC 歌词解析  ====================

/**
 * 解析 LRC 格式歌词为时间轴数组
 * @param {string} lrcText - LRC 歌词文本
 * @returns {Array<{time: number, text: string}>}
 */
function parseLyric(lrcText) {
  if (!lrcText) return []
  const lines = lrcText.split('\n')
  const result = []
  lines.forEach(line => {
    const match = line.match(/\[(\d{2}):(\d{2})(?:\.(\d{2,3}))?\](.*)/)
    if (match) {
      const min = parseInt(match[1])
      const sec = parseInt(match[2])
      const ms = match[3] ? parseInt(match[3].padEnd(3, '0').slice(0, 3)) : 0
      const text = match[4].trim()
      if (text) {
        result.push({ time: min * 60 + sec + ms / 1000, text })
      }
    }
  })
  return result
}

/**
 * 将歌曲数据格式化为统一 Song 对象
 * @param {Object} raw - 原始歌曲数据
 * @returns {Object}
 */
function normalizeSong(raw) {
  return {
    id: raw.id,
    name: raw.name || raw.songName || '未知歌曲',
    artists: (raw.artists || raw.ar || []).map(a => ({ id: a.id, name: a.name })),
    album: raw.album || raw.al || { name: '未知专辑', picUrl: '' },
    duration: raw.duration || raw.dt || 0,
    fee: raw.fee || 0,  // 0=免费, 1=VIP, 4=版权限制
    picUrl: (raw.album || raw.al || {}).picUrl || (raw.album || {}).pic_str || raw.picUrl || '',
  }
}

module.exports = {
  USE_MOCK,
  searchSongs,
  getSongUrl,
  getSongDetail,
  getLyric,
  getUserPlaylist,
  getPlaylistDetail,
  getRecommendByMood,
  recordPlayHistory,
  getPlayHistory,
  clearPlayHistory,
  getUserPreference,
  parseLyric,
  normalizeSong,
}
