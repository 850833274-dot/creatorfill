"""Business proposals are deliberately distinct from verified site fields."""
PROPOSALS = {
    '粉丝数': ('followers_wan', '粉丝指数按万换算；用户已确认对应粉丝数'),
    '粉丝数（RPA）': ('followers', '粉丝指数换算总数，保留页面显示精度'),
    '地域（RPA）': ('region', '达人地域；不是粉丝地域'),
    '月视频数（RPA）': ('videos_30d', '近30天视频数；需核对自然月/滚动30天'),
    '近30天播放量中位数(RPA)': ('play_median_30d', '近30天全部视频；取消只看带货视频，重点指标播放量（用户确认中位数）'),
    '平均件单价（RPA）': ('item_price', '近30天带货分析核心数据平均件单价；不取直播/视频件单价'),
    '月销售额': ('settlement_30d', '近30天结算总额，区间保留区间；用户已确认映射'),
    '近30天直播场数': ('lives_30d', '近30天场景分析→直播；取消只看带货直播→直播场次'),
    '近30天带货视频数': ('commerce_videos_30d', '近30天场景分析→视频；勾选只看带货视频→视频数量'),
    '达人UID': ('creator_id', '唯一ID；须核对 Excel 现有UID与平台口径'),
}


def proposal(label):
    if '公式' in label:
        return None
    return PROPOSALS.get(label.replace('\n', '').replace(' ', ''))
