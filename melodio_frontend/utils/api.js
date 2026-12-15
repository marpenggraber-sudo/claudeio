/**
 * utils/api.js
 * MS_Melodio 后端 API 适配层
 *
 * 所有接口请求统一通过此文件，方便后续维护和调试
 */

const app = getApp()

// API 基础配置 — 所有请求统一通过网关
const API_CONFIG = {
  // 网关统一入口
  gatewayBaseURL: 'http://localhost:8080',

  // 请求超时时间
  timeout: 10000
}

/**
 * 统一请求封装
 */
function request(url, options = {}) {
  return new Promise((resolve, reject) => {
    const {
      method = 'GET',
      data = {},
      header = {},
      timeout = API_CONFIG.timeout
    } = options

    wx.request({
      url,
      method,
      data,
      timeout,
      header: {
        'Content-Type': 'application/json',
        ...header
      },
      success: (res) => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
        } else {
          reject({
            statusCode: res.statusCode,
            message: res.data?.message || `HTTP ${res.statusCode}`,
            data: res.data
          })
        }
      },
      fail: (err) => {
        reject({
          statusCode: 0,
          message: err.errMsg || '网络请求失败',
          error: err
        })
      }
    })
  })
}

/**
 * 获取当前用户ID
 */
function getUserId() {
  return wx.getStorageSync('music_userId') || wx.getStorageSync('user_id')
}

// ==================== 用户服务 API ====================

/**
 * 登录
 */
function login(account, password, cookie) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/login`, {
    method: 'POST',
    data: { account, password, cookie }
  })
}

/**
 * 用户注册
 */
function register(account, password, cookie) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/register`, {
    method: 'POST',
    data: { account, password, cookie }
  })
}

/**
 * 网易云登录（手机号/邮箱）
 */
function neteaseLogin(loginType, account, password) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/netease-login`, {
    method: 'POST',
    data: { loginType, account, password }
  })
}

/**
 * 验证 Cookie 状态
 */
function checkCookieStatus(cookie) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/cookie-status?cookie=${encodeURIComponent(cookie)}`, {
    method: 'GET'
  })
}

/**
 * 发送验证码
 */
function sendCaptcha(phone) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/send-captcha?phone=${phone}`, {
    method: 'POST'
  })
}

/**
 * 验证码登录
 */
function captchaLogin(phone, captcha) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/captcha-login`, {
    method: 'POST',
    data: { phone, captcha }
  })
}

/**
 * 生成二维码 Key
 */
function generateQrKey() {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/qr-key`, {
    method: 'GET'
  })
}

/**
 * 创建二维码图片
 */
function createQrImage(key) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/qr-create?key=${key}`, {
    method: 'GET'
  })
}

/**
 * 检查二维码状态
 */
function checkQrStatus(key) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/qr-check?key=${key}`, {
    method: 'GET'
  })
}

/**
 * 完成二维码登录
 */
function completeQrLogin(cookie) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/qr-login?cookie=${encodeURIComponent(cookie)}`, {
    method: 'POST'
  })
}

/**
 * 更新用户昵称
 */
function updateNickname(userId, nickname) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/user/update-nickname`, {
    method: 'POST',
    data: { userId, nickname }
  })
}

// ==================== 音乐服务 API ====================

/**
 * 搜索歌曲
 */
function searchSongs(keywords, userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/search?keywords=${encodeURIComponent(keywords)}&userId=${uid}`, {
    method: 'GET'
  })
}

/**
 * 获取歌曲播放 URL
 */
function getPlayUrl(songId, userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/play-url?songId=${songId}&userId=${uid}`, {
    method: 'GET'
  })
}

/**
 * 获取歌词
 */
function getLyric(songId) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/lyric/new?id=${songId}`, {
    method: 'GET'
  })
}

/**
 * 记录播放历史
 */
function recordPlayHistory(playData) {
  const userId = playData.userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/play-history`, {
    method: 'POST',
    data: {
      userId,
      songId: playData.songId,
      songName: playData.songName,
      artist: playData.artist,
      duration: playData.duration,
      completed: playData.completed
    }
  })
}

/**
 * 获取播放历史
 */
function getPlayHistory(userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/play-history?userId=${uid}`, {
    method: 'GET'
  })
}

/**
 * 清空播放历史
 */
function clearPlayHistory(userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/play-history?userId=${uid}`, {
    method: 'DELETE'
  })
}

/**
 * 获取用户偏好分析
 */
function getUserPreference(userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/user-preference?userId=${uid}`, {
    method: 'GET'
  })
}

/**
 * 从缓存获取歌曲ID
 */
function getCacheSongId(index, userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/cache-song-id?index=${index}&userId=${uid}`, {
    method: 'GET'
  })
}

// ==================== AI 服务 API ====================

/**
 * AI 聊天（意图识别 + 推荐）
 */
function aiChat(message, userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/chat`, {
    method: 'POST',
    data: { message, userId: uid }
  })
}

/**
 * 获取 AI 问候语
 */
function getAiGreeting(userId) {
  const uid = userId || getUserId()
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/greeting?userId=${uid}`, {
    method: 'GET'
  })
}

/**
 * 获取歌曲风格
 */
function getSongGenre(songId, songName, artist) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/genre?songId=${songId}&songName=${encodeURIComponent(songName)}&artist=${encodeURIComponent(artist)}`, {
    method: 'GET'
  })
}

/**
 * 批量获取歌曲风格
 */
function getBatchGenres(songs) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/music/genres/batch`, {
    method: 'POST',
    data: songs
  })
}

// ==================== 排行榜 API ====================

/**
 * 获取排行榜列表
 * @param {string} type - hot | new | rising
 */
function getRankList(type) {
  return request(`${API_CONFIG.gatewayBaseURL}/api/rank/list?type=${type}`, {
    method: 'GET'
  })
}

/**
 * 刷新所有排行榜缓存
 */
function refreshAllRanks() {
  return request(`${API_CONFIG.gatewayBaseURL}/api/rank/refresh-all`, {
    method: 'POST'
  })
}

// ==================== 导出 ====================

module.exports = {
  // 配置
  API_CONFIG,

  // 工具方法
  request,
  getUserId,

  // 用户服务
  login,
  register,
  neteaseLogin,
  checkCookieStatus,
  sendCaptcha,
  captchaLogin,
  generateQrKey,
  createQrImage,
  checkQrStatus,
  completeQrLogin,
  updateNickname,

  // 音乐服务
  searchSongs,
  getPlayUrl,
  getLyric,
  recordPlayHistory,
  getPlayHistory,
  clearPlayHistory,
  getUserPreference,
  getCacheSongId,

  // AI 服务
  aiChat,
  getAiGreeting,
  getSongGenre,
  getBatchGenres,

  // 排行榜
  getRankList,
  refreshAllRanks
}
