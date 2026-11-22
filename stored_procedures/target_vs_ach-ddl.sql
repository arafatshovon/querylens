ALTER PROCEDURE usp_RptTargetVsAch
	@user_id				AS VARCHAR(20)	= '',
	@TTYCode				AS VARCHAR(5) = '',
	@DistCode				AS VARCHAR(10) = '',
	@SRCode					AS VARCHAR(6) = '',
	@Period					AS VARCHAR(6) = '',
	@Start					AS INT = 0,
	@Limit					AS INT = 0
AS
--*/
SET NOCOUNT ON
SET ANSI_NULLS ON
SET ANSI_WARNINGS ON
/*
--exec usp_RptTargetVsAch '', '', '2019-07-01', '2019-07-21'
DECLARE
	@user_id				AS VARCHAR(20),
	@TTYCode				AS VARCHAR(5),
	@DistCode				AS VARCHAR(10),
	@SRCode					AS VARCHAR(6) = '',
	@Period					AS VARCHAR(6) = ''

SET @user_id				= ''
SET @TTYCode				= ''
set @DistCode				= ''
SET @SRCode					= ''
SET @Period					= '202607'
--*/

DECLARE @territory TABLE 
(
	[Code] [VARCHAR] (10)
)

DECLARE @dist TABLE (
	[DistributorCode] [VARCHAR] (10)
)

IF ((SELECT COUNT(territory_code) 
	FROM user_territory
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO @territory
		SELECT territory_code
		FROM user_territory
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO @territory
		SELECT TerritoryCode	
		FROM Territory
	END

IF ((SELECT COUNT(distributor_code) 
	FROM user_distributor
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO @dist
		SELECT distributor_code
		FROM user_distributor
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO @dist
		SELECT d.distributorcode
		FROM Distributor d
			INNER JOIN @territory t
				ON d.TerritoryCode = t.Code
	END

CREATE TABLE #tar (
	[territorycode] 		[VARCHAR] (5),
	[TerritoryName] 		[VARCHAR] (40),
	[distributorcode] 		[VARCHAR] (3),
	[sdmscode] 				[VARCHAR] (100),
	[distributorname] 		[VARCHAR] (50),
	[srcode] 				[VARCHAR] (6),
	[srname] 				[VARCHAR] (50),
	[period] 				[VARCHAR] (6),
	[targetvalue] 			[NUMERIC] (38, 2) NOT NULL DEFAULT (0)
)

IF @Period = '' SET @Period = CONVERT(VARCHAR(6), GETDATE(), 112)

SELECT DISTINCT sb.srcode, b.beatcode
INTO #tgtsr
FROM SRBeat sb
	INNER JOIN sr
		ON sb.SRCode = sr.SRCode
	INNER JOIN (
		SELECT DISTINCT beatcode
		FROM SRTarget st						
		WHERE Period = @Period			
	) b ON sb.BeatCode = b.BeatCode
WHERE (@srcode = '' OR sb.srcode = @srcode)	

INSERT INTO #tar
SELECT d.territorycode, t.TerritoryName, sr.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, 
	d.distributorname, sr.srcode, sr.srname, st.period, 
	ISNULL((CASE WHEN SUM(Targetqty) > 0 
		THEN SUM(Targetqty * UnitPrice)
		ELSE SUM(TargetValue) 
	END), 0) AS targetvalue
FROM SR
	INNER JOIN #tgtsr srt
		ON sr.SRCode = srt.SRCode
	INNER JOIN SRTarget st
		ON srt.BeatCode = st.BeatCode	
	INNER JOIN Distributor d
		ON sr.DistributorCode = d.DistributorCode
	INNER JOIN Territory t
		ON d.TerritoryCode = t.TerritoryCode
	INNER JOIN @dist ud
		ON d.DistributorCode = ud.DistributorCode
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
WHERE (@TTYCode = '' OR d.TerritoryCode = @TTYCode)
	AND (@DistCode = '' OR d.DistributorCode = @DistCode)	
	AND (@SRCode = '' OR sr.SRCode = @SRCode)
	AND (@Period = '' OR st.Period = @Period)
GROUP BY d.territorycode, t.TerritoryName, sr.distributorcode, 
	ISNULL(dm.HygieneCode, d.CustomerCodePrimary),
	d.distributorname, sr.srcode, sr.srname, st.period

CREATE TABLE #ach (
	[territorycode] 		[VARCHAR] (5),
	[TerritoryName] 		[VARCHAR] (40),
	[distributorcode] 		[VARCHAR] (3),
	[sdmscode] 		[VARCHAR] (100),
	[distributorname] 		[VARCHAR] (50),
	[srcode] 		[VARCHAR] (6),
	[srname] 		[VARCHAR] (50),
	[period] 		[VARCHAR] (6) NULL,
	[achievement] 		[NUMERIC] (38, 4) NULL
)

INSERT INTO #ach
SELECT d.territorycode, t.TerritoryName, oim.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, 
	d.distributorname, sr.srcode, sr.srname, LEFT(CONVERT(VARCHAR(35), oim.OrderDate, 112), 6) AS period,
	SUM((oid.DeliveryQty * (oid.UnitPrice+oid.unitvat))-(oid.Discount + oid.manDiscount)) AS achievement
FROM DeliveryInvoiceMaster oim
	INNER JOIN DeliveryInvoiceDetails oid
		ON oim.InvoiceID = oid.InvoiceID
	INNER JOIN sr
		ON oim.SRCode = sr.SRCode
	INNER JOIN Distributor d
		ON oim.DistributorCode = d.DistributorCode
	INNER JOIN Territory t
		ON d.TerritoryCode = t.TerritoryCode
	INNER JOIN @dist ud
		ON d.DistributorCode = ud.DistributorCode
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
WHERE (@TTYCode = '' OR d.TerritoryCode = @TTYCode)
	AND (@DistCode = '' OR D.DistributorCode = @DistCode)	
	AND (@SRCode = '' OR sr.SRCode = @SRCode)	
	AND (@Period = '' OR LEFT(CONVERT(VARCHAR(35), oim.OrderDate, 112), 6) = @Period)
GROUP BY d.territorycode, t.TerritoryName, oim.DistributorCode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary),
	d.distributorname, sr.SRCode, sr.SRName, LEFT(CONVERT(VARCHAR(35), oim.OrderDate, 112), 6)

SELECT TerritoryCode + ' - ' + TerritoryName AS area, 
	period AS period, distributorcode AS distributorcode,
	sdmscode AS sdmscode, 
	distributorname AS distributorname, 
	srcode AS srcode, srname AS srname,
	CAST(0 AS NUMERIC(18, 2)) AS targetvalue, CAST(ISNULL(achievement, 0) AS NUMERIC(18, 2)) AS achievement, 
	TerritoryCode AS TerritoryCode
INTO #far
FROM #ach 

INSERT INTO #far
SELECT TerritoryCode + ' - ' + TerritoryName AS area, 
	period AS period, distributorcode AS distributorcode,
	sdmscode AS sdmscode, 
	distributorname AS distributorname, 
	srcode AS srcode, srname AS srname,
	CAST(ISNULL(targetvalue, 0) AS NUMERIC(18, 2)) AS targetvalue, CAST(0 AS NUMERIC(18, 2)) AS achievement, 
	TerritoryCode AS TerritoryCode
FROM #tar tr

SELECT ISNULL(sb.region, '') AS division, ISNULL(sb.zone, '') AS zone, tr.*
FROM (
		SELECT area, period, distributorcode,sdmscode, 
			distributorname, srcode, srname, SUM(targetvalue) AS targetvalue, SUM(achievement) AS achievement, 
			CAST((CASE WHEN ISNULL(SUM(targetvalue), 0) = 0 THEN 0 ELSE ((SUM(achievement)/SUM(targetvalue)) * 100) END) AS NUMERIC(18, 2)) AS percentage,
			territorycode
		FROM #far ac		
		GROUP BY area, period, distributorcode,sdmscode, 
			distributorname, srcode, srname, territorycode	
) tr LEFT JOIN v_srbasic sb
	ON TerritoryCode = sb.ttycode
ORDER BY ISNULL(sb.region, ''), ISNULL(sb.zone, ''), tr.territorycode, tr.distributorcode, tr.period DESC, 
	tr.sdmscode

SELECT '8' AS [Division], '8' AS [Zone], '12' AS [Area], '8' AS [period], '10' AS [DB Code], '10' AS [SDMS Code],
	'24' AS [DB Name], '8' AS [SR Code], '24' AS [SR Name], '14' AS [Target], '14' AS [Achievement], 
	'14' AS [Percentage %]

DROP TABLE #tar
DROP TABLE #ach
DROP TABLE #far
DROP TABLE #tgtsr