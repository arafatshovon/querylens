CREATE PROCEDURE usp_LoadCustomerExport
	@user_id				AS VARCHAR(20)	= '',
	@DistCode				AS VARCHAR(10) = '',
	@BeatCode				AS VARCHAR(6) = '',
	@Start					AS INT = 0,
	@Limit					AS INT = 0
AS
--*/

SET NOCOUNT ON
SET ANSI_WARNINGS ON
SET ANSI_NULLS ON
/*
--exec usp_LoadCustomerExport '', '', 0, 0
DECLARE		
	@user_id				AS VARCHAR(20),
	@DistCode	AS VARCHAR(10),
	@BeatCode		AS VARCHAR(6),
	@Start					AS INT = 0,
	@Limit					AS INT

SET @user_id = ''
SET @DistCode = 'ADV'
SET @BeatCode = ''
SET @Start					= 0
SET	@Limit					= 0

--*/
CREATE TABLE #territory
(
	[Code] [VARCHAR] (10)
)

CREATE TABLE #dist
(
	[DistributorCode] [VARCHAR] (10)
)

IF ((SELECT COUNT(territory_code) 
	FROM user_territory
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO #territory
		SELECT territory_code
		FROM user_territory
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO #territory
		SELECT TerritoryCode	
		FROM Territory
	END

IF ((SELECT COUNT(distributor_code) 
	FROM user_distributor
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO #dist
		SELECT distributor_code
		FROM user_distributor
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO #dist
		SELECT d.distributorcode
		FROM Distributor d
			INNER JOIN #territory t
				ON d.TerritoryCode = t.Code
	END

CREATE TABLE #location
(
	[distributorcode]	[varchar] (10),
	[locationcode]	[varchar] (10),
	[locationname]	[varchar] (100)
)
INSERT INTO #location
SELECT DISTINCT d.DistributorCode, l.locationcode, l.locationname
FROM [192.168.100.171].[SDMSMirror].[dbo].Location l
	INNER JOIN [192.168.100.171].[SDMSMirror].[dbo].CustomerLocation cl
		ON l.LocationCode = cl.LocationCode
	INNER JOIN DistributorHygieneMapping dm
		ON cl.customercode = dm.HygieneCode
	INNER JOIN Distributor d		
		ON dm.DistributorCode = d.CustomerCodePrimary
	INNER JOIN #dist ud
		ON d.DistributorCode = ud.DistributorCode
WHERE cl.business = 'K'

SELECT ROW_NUMBER() OVER (ORDER BY c.distributorcode, c.beatcode, c.customercode) AS slno,
	ISNULL(sb.region, '') AS division, ISNULL(sb.zone, '') AS zone, 
	ISNULL(l.locationcode, '') AS locationcode, ISNULL(l.locationname, '')  AS locationname, 
	t.TerritoryName AS area, c.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, 
	d.distributorname, ISNULL(sr.srcode, '') AS srcode, ISNULL(sr.srname, '') AS srname, c.beatcode, 
	b.beatname, ISNULL(bt.TypeName, '') AS beattype, c.customercode, c.customername, 
	c.customernamebangla, c.contactperson, c.phone, c.mobile, c.add1, c.add1bangla, b.upazilla, c.channeltype,
	c.active, (CASE WHEN cl.CustomerCode IS NULL THEN 'N' ELSE 'Y' END) AS geotagged, cl.Latitude, cl.Longitude,
	CAST(ISNULL((SELECT STUFF((SELECT DISTINCT
			', ' + MobileNo
		FROM CustomerMobile t2
		WHERE t2.CustomerCode = c.CustomerCode	
			AND Created_by <> 'sys'
		FOR XML PATH('')
	), 1, 2, '')), '') AS VARCHAR(4000)) AS newmobile, CAST(LEFT(c.CreateDate, 11) AS DATE) AS addeddate
FROM Customer c
	INNER JOIN Distributor d
		ON c.DistributorCode = d.DistributorCode
	INNER JOIN Beat b
		ON c.BeatCode = b.BeatCode
	LEFT JOIN (
		SELECT sr.DistributorCode, sr.srcode, sr.srname, sb.beatcode
		FROM sr
			INNER JOIN SRBeat sb
				ON sr.srcode = sb.SRCode
		) sr ON b.BeatCode = sr.BeatCode
	INNER JOIN Territory t
		ON d.TerritoryCode = t.TerritoryCode
	INNER JOIN #dist ud
		ON d.DistributorCode = ud.DistributorCode
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
	LEFT JOIN BeatType bt
		ON b.BeatType = bt.beattype
	LEFT JOIN CustomerLocation cl
		ON c.CustomerCode = cl.CustomerCode
	LEFT JOIN v_srbasic sb
		ON d.TerritoryCode = sb.ttycode
	LEFT JOIN #location l
		ON d.DistributorCode = l.distributorcode
WHERE (@DistCode = '' OR (d.DistributorCode = @DistCode OR d.CustomerCodePrimary = @DistCode))
	AND (@BeatCode = '' OR c.BeatCode = @BeatCode)
ORDER BY c.distributorcode, c.beatcode, c.customercode

SELECT '10' AS [SL No], '8' AS [Division], '8' AS [Zone], '6' AS [Location Code], '6' AS [Location], 
	'15' AS [Area], '10' AS [Distributor Code], '15' AS [SDMS Code],
	'25' AS [Distributor], '10' AS [SR Code], '25' AS [SR Name], 
	'10' AS [Beat Code], '25' AS [Beat Name], '8' AS [Beat Type], '10' AS [Customer Code], '25' AS [Customer Name],
	'25' AS [Bangla Name], '25' AS [Contact Person], '15' AS [Phone], '15' AS [Mobile], '30' AS [Address], 
	'30' AS [Bangla Address],'10' AS [Thana/Upazilla], '10' AS [Channel Type], '10' AS [Active], '10' AS [GEO Tagged], 
	'10' AS [Latitude], '10' AS [Longitude], '10' AS [New Mobile], '10' AS [Added Date]

DROP TABLE #dist
DROP TABLE #location
DROP TABLE #territory