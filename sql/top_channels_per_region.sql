-- Top 10 channels by total trending views in each region
SELECT region, rank_in_region, channel_title, total_views, total_videos, times_trending, categories
FROM channel_analytics
WHERE rank_in_region <= 10
ORDER BY region, rank_in_region;
