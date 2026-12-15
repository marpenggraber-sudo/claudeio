const api = require('../../utils/api')

const tabDescriptions = {
  hot: '全站用户最喜爱歌曲',
  new: '近期热门新歌',
  rising: '播放量快速增长'
}

Page({
  data: {
    currentTab: 'hot',
    rankList: [],
    isLoading: false,
    isRefreshing: false,
    tabDesc: '全站用户最喜爱歌曲'
  },

  onLoad() {
    this.loadRankData('hot')
  },

  // 加载排行榜数据
  async loadRankData(tab) {
    this.setData({ isLoading: true })
    try {
      const res = await api.getRankList(tab)
      const list = Array.isArray(res) ? res : []
      // 格式化播放量
      const formatted = list.map(item => ({
        ...item,
        playCountText: this.formatPlayCount(item.playCount)
      }))
      this.setData({ rankList: formatted })
    } catch (err) {
      console.error('加载排行榜失败:', err)
      wx.showToast({ title: '加载失败', icon: 'none' })
      this.setData({ rankList: [] })
    } finally {
      this.setData({ isLoading: false })
    }
  },

  // 切换榜单
  switchTab(e) {
    const tab = e.currentTarget.dataset.tab
    this.setData({
      currentTab: tab,
      tabDesc: tabDescriptions[tab]
    })
    this.loadRankData(tab)
  },

  // 刷新排行榜
  async refreshRank() {
    if (this.data.isRefreshing) return
    this.setData({ isRefreshing: true })
    try {
      await api.refreshAllRanks()
      await this.loadRankData(this.data.currentTab)
      wx.showToast({ title: '已刷新', icon: 'success' })
    } catch (err) {
      console.error('刷新排行榜失败:', err)
      wx.showToast({ title: '刷新失败', icon: 'none' })
    } finally {
      setTimeout(() => {
        this.setData({ isRefreshing: false })
      }, 600)
    }
  },

  // 播放歌曲（跳回首页并传递歌曲信息）
  playSong(e) {
    const item = e.currentTarget.dataset.item
    // 将歌曲信息存入缓存，首页 onShow 时会读取
    const songData = {
      id: item.songId,
      title: item.songName,
      artist: item.artist,
      timestamp: Date.now()
    }
    const key = `add_to_queue_${Date.now()}_${Math.random()}`
    wx.setStorageSync(key, JSON.stringify(songData))

    wx.showToast({ title: '已添加到队列', icon: 'success' })

    // 延迟跳回首页，让首页检测缓存并播放
    setTimeout(() => {
      wx.switchTab({ url: '/pages/index/index' })
    }, 800)
  },

  // 返回上一页
  goBack() {
    wx.navigateBack()
  },

  // 格式化播放量
  formatPlayCount(count) {
    if (count >= 10000) {
      return (count / 10000).toFixed(1) + 'W'
    }
    return String(count)
  }
})
